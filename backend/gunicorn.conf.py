import os


def on_starting(server):
    # Send traces and logs to Application Insights when it's configured.
    if os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING"):
        from azure.monitor.opentelemetry import configure_azure_monitor

        configure_azure_monitor()
