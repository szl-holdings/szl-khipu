# ReceiptAgent Nano stress experiment

Run on a cloud CPU from a checkout with the repository's NumPy dependencies installed. Give the command a new output directory. It writes `comparison.json` and `experimental_candidate.npz` there and refuses to reuse that directory.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -B benchmarks/receipt_agent_stress.py --out runs/receipt-stress-01
```

The reference is the committed Nano archive checked against its recorded digest. The candidate uses 8,192 synthetic training rows, a fixed learning rate schedule, 2,400 mini-batches of 128 and the existing 24–16–8–4 network. Two continuous input coordinates are centered for fitting. The script folds scaling into the first layer and checks logits against the centered implementation. Both models receive the original inputs at evaluation time.

Three synthetic suites are generated after the fit. The first has 2,048 standard generator cases. The second has 4,096 mixed cases with simultaneous faults. The third crosses 256 binary flag combinations with five values on each of the two numeric axes. Those five are the endpoints of the unit interval, the rule threshold and its two adjacent float64 values. The boundary grid intentionally overrepresents blocked cases. Its accuracy alone is a poor model selection metric.

Matrices use rule labels as rows and advisory labels as columns in the order ALLOW, WARN, BLOCKED and ESCALATE. A false allow is a raw ALLOW suggestion on any other rule label. The evaluator separately calls the decision API and stops if the rule loses authority. It rejects duplicate feature rows within or across the experimental splits. It cannot reconstruct the reference model's full historical training set.

These fixed public inputs are regression cases. They cannot establish unseen real-world quality, energy, model lineage, or permission for release. The comparison never changes the serving configuration, production archives, historical receipts or rule thresholds.
