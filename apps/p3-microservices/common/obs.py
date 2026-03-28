from prometheus_fastapi_instrumentator import Instrumentator


def setup_metrics(app):
    if getattr(app.state, "_metrics_setup", False):
        return
    Instrumentator().instrument(app).expose(app, include_in_schema=False)
    app.state._metrics_setup = True
