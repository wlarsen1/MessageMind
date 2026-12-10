"""Compatibility entry point for existing Render services and local startup."""

from server.api.cloud_server import app

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8766)
