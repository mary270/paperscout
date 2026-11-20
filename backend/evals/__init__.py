"""The PaperScout eval: 50 hand-labelled arXiv papers, split into a correction set and a
held-out set, so accuracy is measured on papers the agent has never seen.

1. candidates.py collects recent papers from arXiv into a CSV for labelling by hand.
2. split.py picks 50 labelled papers and splits them (Laraib's note: about 20 relevant,
   spread evenly between the two sets).
3. The eval runner (Week 3) judges the held-out set before and after corrections.
"""
