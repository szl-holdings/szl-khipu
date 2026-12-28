# TinyKhipu curriculum label repair

The old generator matched formula IDs as substrings. For seed `20260721`,
row 5 asked about `F18`, offered `F1 spare`, and labeled the example
`NAVIGATE` while citing `ABSTAIN other`. There was no offered F18 handle.
Seeds 11, 23 and 37 also contain false positive labels under the same
independent identifier check.

Curriculum labels now require whole formula identifiers. Citation labels
come from the actual matching handle positions. The random draws and example
text stay reproducible; corrected labels make the generated training data a
new source-versioned dataset. Record the source commit and generated-data
hash when using this version. Existing published weights and receipts do not
become results of the corrected curriculum.

This is a label-integrity repair, not a model qualification or promotion.
The legacy `tok_id` encoding and `forward` architecture are unchanged.
The legacy tokenizer still conflates F1 with longer F1-prefixed tokens, and
the decision head still reads the query without the offered handles.
Those limitations require a separately identified architecture/tokenizer
candidate and independent evaluation. The existing format-validity score
is not semantic correctness.

Regression coverage uses an independently written F+digits token oracle
over 8,000 generated rows, concrete prefix counterexamples, exact identifier
boundaries and deterministic replay. No GPU run or Hub publication is
required for these checks.

## Formula lookup at inference

The HTTP endpoint uses `tiny-khipu.formula-id.v1`. Python callers can opt in
with `TinyKhipu.grounded_forward(example)`. The raw `forward` method, weights,
tokenizer, training procedure and historical metrics are unchanged.

A lookup needs one distinct supported formula number in the query. Repeating
the same number is fine. The decoder will only cite an offered note containing
that whole identifier. It ranks eligible notes by the model's original citation
scores and resolves ties in input order. It preserves any model abstention.
The two demos send explicit example handles. Omitting handles or sending an
empty list produces an abstention. Malformed handles and duplicate IDs return
HTTP 400.

`decision` and `cited` describe the constrained result. `raw_decision` and
`p` describe the original model. The historical `hallucinated` count only
checks whether IDs were offered. An identifier match cannot establish whether
the note supports a factual claim.

Run `python -m unittest discover -s tests -p test_tiny_khipu_grounding.py`
to replay the paired lookup test. It covers 8 target numbers, 7 alternative
numbers, both note orders, both assignments of the words “node” and “spare”,
and the presence or absence of the target. The 448 synthetic cases evaluate
identifier selection and abstention. They provide no evidence of general
reasoning quality.
