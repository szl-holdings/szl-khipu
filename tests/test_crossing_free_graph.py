"""Offline checks for the bounded exact graph term; no spatial claims."""
import hashlib,json,itertools,unittest
from szl_khipu.crossing_free_graph import crossing_free_record, GraphTermHold


class CrossingFreeGraphTests(unittest.TestCase):
    def test_known_values(self):
        cases=[
            (0,[],[[0,1]]),
            (1,[],[[0,-1]]),
            (3,[(0,1),(1,2)],[]),
            (1,[(0,0)],[[0,-1],[1,1]]),
            (1,[(0,0),(0,0)],[[0,-1],[1,2],[2,-1]]),
            (2,[(0,1)]*3,[[0,-2],[1,3],[2,-1]]),
        ]
        for n,edges,want in cases:
            with self.subTest(n=n,edges=edges):
                self.assertEqual(crossing_free_record(n,edges)["polynomial_t"],want)

    def test_all_small_simple_graphs_and_reordering(self):
        for n in range(5):
            possible=list(itertools.combinations(range(n),2))
            for mask in range(1<<len(possible)):
                edges=[e for i,e in enumerate(possible) if mask>>i&1]
                with self.subTest(n=n,mask=mask):
                    r=crossing_free_record(n,edges)
                    self.assertEqual(r,crossing_free_record(n,[(b,a) for a,b in edges[::-1]]))
                    relabeled=[(n-1-a,n-1-b) for a,b in edges]
                    self.assertEqual(r["polynomial_t"],crossing_free_record(n,relabeled)["polynomial_t"])

    def test_multiedge_compression(self):
        r=crossing_free_record(2,[(0,1)]*12)
        self.assertEqual(r["evaluation"]["subset_count"],4096)
        self.assertLessEqual(r["evaluation"]["peak_partition_states"],13)

    def test_digest_and_scope(self):
        r=crossing_free_record(2,[(0,1)]*3)
        digest=r.pop("sha256")
        raw=json.dumps(r,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")
        self.assertEqual(digest,hashlib.sha256(b"szl-khipu-crossing-free-v1\0"+raw).hexdigest())
        self.assertFalse(r["spatial_embedding_verified"])
        self.assertFalse(r["signature_verified"])
        self.assertFalse(r["production_authority"])
        self.assertEqual(r["scope"],"CROSSING_FREE_GRAPH_TERM_ONLY")
        self.assertNotEqual(digest,crossing_free_record(3,[(0,1)]*3)["sha256"])

    def test_malformed_and_out_of_bound(self):
        for n,edges in [(True,[]),(-1,[]),(7,[]),("2",[]),(2,None),(2,"0,1"),(2,[(0,1)]*13),(2,[(0,2)]),(2,[(True,1)]),(2,[(0,1,1)]),(0,[(0,0)]),(2,[1]),(2,iter([(0,1)]))]:
            with self.subTest(n=n,edges=repr(edges)):
                with self.assertRaises(GraphTermHold):
                    crossing_free_record(n,edges)

if __name__=="__main__":
    unittest.main()

