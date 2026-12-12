"""Offline relevance evaluation for scoped semantic search (Phase 6, RET-04).

Pure scoring logic: relevance judgement against the reviewed golden set, hit@k and MRR, the BM25
and seeded random baselines, and the single-sourced quality bar. The package never feeds the
search API: nothing under services/knowledge/search or services/knowledge/api may import it.
"""
