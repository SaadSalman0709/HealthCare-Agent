"""
src/graph/__init__.py
─────────────────────
Graph sub-package.

HealthcareTriageWorkflow is imported lazily here to avoid a circular import
chain that arises when workflow.py is imported before agents/manager.py is
fully initialised.  Use a direct import in code that needs it:

    from src.graph.workflow import HealthcareTriageWorkflow
"""
