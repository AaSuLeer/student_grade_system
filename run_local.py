from app import create_app
from https_server import serve_https


app = create_app()


if __name__ == "__main__":
    serve_https(app)
