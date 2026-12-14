"""The Part B assistant: cited, scoped, streamed answers over the knowledge retriever (Phase 10).

Runs as its own container (OD-10-1), never inside the knowledge API process. Only files in this
package may import langgraph, anthropic or langchain_core (tests/knowledge/search/test_retriever_adapter.py).
"""
