"""Read the client's marked-up feedback on our exported drawings.

Analysis tooling, not product and not the scoring harness: it never imports
app.pipeline or app.eval. Operator-run through read_feedback.py, because it
opens client drawings (CLAUDE.md §1).
"""
