"""Prepare a signed Khipu draft. Publication belongs to the release owner."""
import json
import os
import re
import subprocess
import tempfile
import tomllib
from datetime import datetime, timezone
from pathlib import Path

MANIFEST = "release-manifest.json"
FILES = (MANIFEST, MANIFEST + ".sig", MANIFEST + ".crt")
REPO = "szl-holdings/szl-khipu"


def command(*args):
    env = os.environ.copy()
    if args[0] != "gh":
        env.pop("GH_TOKEN", None)
    return subprocess.check_output(args, env=env)


def api(path, *options):
    return json.loads(command("gh", "api", f"repos/{REPO}/{path}", *options))


def source():
    with open("pyproject.toml", "rb") as stream:
        project = tomllib.load(stream)["project"]
    tag = os.environ["GITHUB_REF_NAME"]
    head = os.environ["GITHUB_SHA"]
    if (os.environ["GITHUB_REPOSITORY"] != REPO
            or os.environ["GITHUB_REF"] != f"refs/tags/{tag}"
            or project["name"] != "szl-khipu"
            or not re.fullmatch(r"v[0-9][0-9A-Za-z.]*", tag)
            or tag != "v" + project["version"]):
        raise SystemExit("Expected a Khipu release tag matching pyproject.toml")
    if (not re.fullmatch("[0-9a-f]{40}", head)
            or command("git", "rev-parse", "HEAD").decode().strip() != head):
        raise SystemExit("Checkout differs from signing event")
    return {"schema": "szl.release-manifest/v1", "repo": REPO, "tag": tag, "head_sha": head}


def check_remote(source):
    tag = source["tag"]
    ref = api(f"git/ref/tags/{tag}")
    obj = ref["object"]
    if obj["type"] == "tag":  # Peel an annotated tag.
        obj = api("git/tags/" + obj["sha"])["object"]
    if (ref["ref"] != f"refs/tags/{tag}" or obj["type"] != "commit"
            or obj["sha"] != source["head_sha"]):
        raise SystemExit("Remote tag does not match the signing event")


def lookup(tag):
    # A tag-only lookup can miss drafts. A failed listing must stop the job.
    pages = api("releases?per_page=100", "--paginate", "--slurp")
    if not isinstance(pages, list) or not pages or not all(isinstance(p, list) for p in pages):
        raise SystemExit("Invalid release listing")
    matches = [r for page in pages for r in page if r["tag_name"] == tag]
    if len(matches) > 1:
        raise SystemExit("Ambiguous release history")
    return matches[0] if matches else None


def verify(paths, identity):
    manifest, signature, certificate = paths
    record = json.loads(manifest.read_bytes())
    if any(record.get(key) != value for key, value in identity.items()):
        raise SystemExit("Manifest identity mismatch")
    workflow = f"https://github.com/{REPO}/.github/workflows/release-sign.yml"
    command("cosign", "verify-blob", "--certificate", str(certificate),
            "--certificate-identity", f"{workflow}@refs/tags/{identity['tag']}",
            "--certificate-oidc-issuer", "https://token.actions.githubusercontent.com",
            "--signature", str(signature), str(manifest))


def stage(directory):
    identity = source()
    tag = identity["tag"]
    check_remote(identity)
    release = lookup(tag)
    created = release is None
    paths = [directory / name for name in FILES]

    if created:
        manifest, signature, certificate = paths
        now = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        manifest.write_text(json.dumps({**identity, "generated_at_utc": now}, indent=2) + "\n",
                            encoding="utf-8")
        command("cosign", "sign-blob", "--yes", "--output-signature", str(signature),
                "--output-certificate", str(certificate), str(manifest))
        verify(paths, identity)
        if lookup(tag) is not None:
            raise SystemExit("Release appeared during signing. Run verification again.")
        check_remote(identity)
        # GITHUB_TOKEN cannot start publish-pypi.yml via release.published.
        # An authorized publisher must publish the verified draft separately.
        command("gh", "release", "create", tag, "--repo", REPO, "--draft", "--verify-tag",
                "--target", identity["head_sha"], "--title", f"Release {tag}",
                "--notes", f"Release {tag} at commit {identity['head_sha']}.",
                *map(str, paths))
        release = lookup(tag)
        if release is None or release["draft"] is not True:
            raise SystemExit("Expected one unpublished draft")

    # Never overwrite existing assets, including partial or stale drafts.
    for path in paths:
        matches = [a for a in release["assets"] if a["name"] == path.name]
        if len(matches) != 1 or matches[0]["state"] != "uploaded":
            raise SystemExit(f"Missing or ambiguous signing asset: {path.name}")
        asset = matches[0]
        if type(asset["id"]) is not int or not 0 < asset["size"] <= 65536:
            raise SystemExit("Invalid signing asset metadata")
        data = command("gh", "api", f"repos/{REPO}/releases/assets/{asset['id']}",
                       "-H", "Accept: application/octet-stream")
        if len(data) != asset["size"] or (created and data != path.read_bytes()):
            raise SystemExit("Release asset readback mismatch")
        path.write_bytes(data)
    verify(paths, identity)
    check_remote(identity)
    print(f"Verified {tag} at {identity['head_sha']}. "
          f"Draft: {release['draft']}. This job never publishes to PyPI.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        stage(Path(directory))
