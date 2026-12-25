"""
InternalKnowledgeHub - Flask Application Factory
"""
import logging
import os
import time

import click
from flask import Flask, abort, g, jsonify, request
from flask_compress import Compress
from flask_cors import CORS

from app.core.config import settings
from app.core.database import db
from app.core.extensions import jwt, migrate
from app.core.telemetry import request_id

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

api_metrics = {
    'requests': 0,
    'total_time': 0,
    'endpoints': {}
}


def create_app(config_name: str | None = None) -> Flask:
    app = Flask(__name__)

    Compress(app)
    app.config['COMPRESS_MIMETYPES'] = ['application/json', 'text/html', 'text/css', 'text/javascript']
    app.config['COMPRESS_LEVEL'] = 6
    app.config['COMPRESS_MIN_SIZE'] = 500

    app.config.from_object(settings)
    app.config['SQLALCHEMY_DATABASE_URI'] = settings.DATABASE_URL
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    app.config['SECRET_KEY'] = settings.SECRET_KEY
    app.config['JWT_SECRET_KEY'] = settings.JWT_SECRET_KEY
    app.config['JWT_ACCESS_TOKEN_EXPIRES'] = settings.jwt_access_expires
    app.config['JWT_REFRESH_TOKEN_EXPIRES'] = settings.jwt_refresh_expires
    app.config['MAX_CONTENT_LENGTH'] = settings.MAX_UPLOAD_SIZE

    db.init_app(app)
    jwt.init_app(app)
    migrate.init_app(app, db)

    CORS(
        app, origins=settings.cors_origins_list, supports_credentials=True,
        expose_headers=["X-Request-ID"],
    )

    register_timing_middleware(app)
    register_deployment_controls(app)
    register_blueprints(app)
    register_error_handlers(app)
    register_health_endpoints(app)

    os.makedirs(settings.UPLOAD_PATH, exist_ok=True)
    os.makedirs(settings.CHROMA_PATH, exist_ok=True)

    return app


def register_deployment_controls(app: Flask) -> None:
    @app.before_request
    def enforce_deployment_permissions() -> None:
        if request.endpoint == "auth.register" and app.config["ENVIRONMENT"] in ("demo", "production"):
            abort(403)
        if app.config["ENVIRONMENT"] == "demo" and (
            request.blueprint == "admin"
            or request.endpoint in {
                "documents.reprocess_document", "documents.delete_document",
                "collections.delete_collection", "collections.add_member",
                "collections.remove_member", "auth.change_password",
                "auth.update_current_user", "metrics",
            }
        ):
            abort(403)

    @app.cli.command("create-user")
    @click.argument("email")
    @click.argument("name")
    @click.option("--role", type=click.Choice(["admin", "editor", "viewer"]), default="viewer")
    @click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True,
                  envvar="INSIGHTFORGE_USER_PASSWORD")
    def create_user(email: str, name: str, role: str, password: str) -> None:
        """Provision an account and its private collection from the operator console."""
        from pydantic import ValidationError

        from app.models import UserRole
        from app.schemas import UserRegisterRequest
        from app.services.auth import AuthService

        if len(password) < 16 or len(password.encode("utf-8")) > 72:
            raise click.ClickException("Use a password of at least 16 characters and at most 72 bytes")
        try:
            data = UserRegisterRequest(email=email, name=name, password=password)
            AuthService.register_user(data.email, data.password, data.name, UserRole(role))
        except ValidationError:
            raise click.ClickException("Invalid account details") from None
        except ValueError as error:
            raise click.ClickException(str(error)) from None
        click.echo("Account provisioned")


def register_timing_middleware(app: Flask) -> None:
    @app.before_request
    def start_timer():
        g.start_time = time.monotonic()
        request_id()

    @app.after_request
    def log_request(response):
        if hasattr(g, 'start_time'):
            elapsed = (time.monotonic() - g.start_time) * 1000
            endpoint = request.endpoint or 'unknown'
            method = request.method
            status = response.status_code

            api_metrics['requests'] += 1
            api_metrics['total_time'] += elapsed

            if endpoint not in api_metrics['endpoints']:
                api_metrics['endpoints'][endpoint] = {
                    'count': 0,
                    'total_time': 0,
                    'min_time': float('inf'),
                    'max_time': 0
                }

            ep = api_metrics['endpoints'][endpoint]
            ep['count'] += 1
            ep['total_time'] += elapsed
            ep['min_time'] = min(ep['min_time'], elapsed)
            ep['max_time'] = max(ep['max_time'], elapsed)

            logger.info(
                "request_id=%s method=%s endpoint=%s status=%s duration_ms=%.2f",
                request_id(), method, endpoint, status, elapsed,
            )
            response.headers['X-Request-ID'] = request_id()
            response.headers['X-Response-Time'] = f"{elapsed:.2f}ms"

        return response


def register_blueprints(app: Flask) -> None:
    from app.api.admin import admin_bp
    from app.api.ask import ask_bp
    from app.api.auth import auth_bp
    from app.api.collections import collections_bp
    from app.api.documents import documents_bp
    from app.api.feedback import feedback_bp

    app.register_blueprint(auth_bp, url_prefix='/api/auth')
    app.register_blueprint(documents_bp, url_prefix='/api/documents')
    app.register_blueprint(ask_bp, url_prefix='/api')
    app.register_blueprint(feedback_bp, url_prefix='/api')
    app.register_blueprint(admin_bp, url_prefix='/api/admin')
    app.register_blueprint(collections_bp, url_prefix='/api/collections')


def register_error_handlers(app: Flask) -> None:
    @app.errorhandler(400)
    def bad_request(error):
        return jsonify({'error': 'Bad Request', 'message': str(error.description)}), 400

    @app.errorhandler(401)
    def unauthorized(error):
        return jsonify({'error': 'Unauthorized', 'message': 'Authentication required'}), 401

    @app.errorhandler(403)
    def forbidden(error):
        return jsonify({'error': 'Forbidden', 'message': 'Access denied'}), 403

    @app.errorhandler(404)
    def not_found(error):
        return jsonify({'error': 'Not Found', 'message': 'Resource not found'}), 404

    @app.errorhandler(413)
    def request_entity_too_large(error):
        return jsonify({'error': 'File Too Large', 'message': 'The uploaded file exceeds the maximum allowed size'}), 413

    @app.errorhandler(500)
    def internal_error(error):
        return jsonify({'error': 'Internal Server Error', 'message': 'An unexpected error occurred'}), 500


def register_health_endpoints(app: Flask) -> None:
    @app.route('/health')
    def health():
        return jsonify({'status': 'healthy', 'service': 'InternalKnowledgeHub API'})

    @app.route('/metrics')
    def metrics():
        total_requests = api_metrics['requests']
        avg_time = api_metrics['total_time'] / total_requests if total_requests > 0 else 0

        endpoint_stats = {}
        for endpoint, stats in api_metrics['endpoints'].items():
            if stats['count'] > 0:
                endpoint_stats[endpoint] = {
                    'count': stats['count'],
                    'avg_ms': round(stats['total_time'] / stats['count'], 2),
                    'min_ms': round(stats['min_time'], 2) if stats['min_time'] != float('inf') else 0,
                    'max_ms': round(stats['max_time'], 2)
                }

        return jsonify({
            'total_requests': total_requests,
            'avg_response_time_ms': round(avg_time, 2),
            'endpoints': endpoint_stats
        })

    @app.route('/ready')
    def ready():
        checks = {
            'database': check_database(),
            'ollama': check_ollama(),
            'redis': check_redis(),
            'chroma': check_chroma(),
        }
        all_ready = all(checks.values())
        return jsonify({'ready': all_ready, 'checks': checks}), 200 if all_ready else 503


def check_database() -> bool:
    try:
        db.session.execute(db.text('SELECT 1'))
        return True
    except Exception:
        return False


def check_ollama() -> bool:
    import requests

    try:
        response = requests.get(f"{settings.OLLAMA_HOST}/api/tags", timeout=2)
        response.raise_for_status()
        model_names = {model["name"] for model in response.json()["models"]}
        required = {settings.OLLAMA_MODEL, settings.OLLAMA_EMBED_MODEL}
        return all((name if ":" in name else f"{name}:latest") in model_names for name in required)
    except Exception:
        return False


def check_chroma() -> bool:
    import requests

    try:
        url = f"http://{settings.CHROMA_HOST}:{settings.CHROMA_PORT}/api/v2/heartbeat"
        return requests.get(url, timeout=2).status_code == 200
    except requests.RequestException:
        return False


def check_redis() -> bool:
    try:
        import redis

        with redis.from_url(settings.REDIS_URL, socket_timeout=2, socket_connect_timeout=2) as client:
            return bool(client.ping())
    except Exception:
        return False


app = create_app()

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=8000, debug=settings.DEBUG)
