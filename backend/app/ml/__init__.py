"""Machine-learning layer for the intraday day-trading model.

Pipeline:
  features.py  -> causal feature engineering (identical for train + live)
  labeling.py  -> triple-barrier outcome labels for long entries
  dataset.py   -> build a training table from Alpaca historical bars
  train.py     -> LightGBM meta-labeler w/ purged walk-forward CV, saved to disk
  model.py     -> load model + score p(success) for the latest bar (live gating)
"""
