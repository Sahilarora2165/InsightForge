"""
Tests for admin API endpoints.
"""

from flask.testing import FlaskClient


class TestAdminStats:
    """Tests for admin statistics endpoint."""

    def test_get_stats_as_admin(
        self, client: FlaskClient, admin_auth_headers, test_document
    ):
        """Test getting stats as admin user."""
        response = client.get("/api/admin/stats", headers=admin_auth_headers)
        assert response.status_code == 200
        data = response.json
        assert data["total_documents"] == 1
        assert data["total_users"] == 2
        assert data["total_questions"] == 0

    def test_get_stats_as_regular_user(self, client: FlaskClient, auth_headers):
        """Test getting stats as regular user (should fail)."""
        response = client.get("/api/admin/stats", headers=auth_headers)
        assert response.status_code == 403

    def test_get_stats_no_auth(self, client: FlaskClient):
        """Test getting stats without authentication."""
        response = client.get("/api/admin/stats")
        assert response.status_code == 401


class TestAdminUsers:
    """Tests for admin user management endpoints."""

    def test_list_users_as_admin(self, client: FlaskClient, admin_auth_headers):
        """Test listing users as admin."""
        response = client.get("/api/admin/users", headers=admin_auth_headers)
        assert response.status_code == 200
        data = response.json
        assert "users" in data
        assert isinstance(data["users"], list)

    def test_list_users_as_regular_user(self, client: FlaskClient, auth_headers):
        """Test listing users as regular user (should fail)."""
        response = client.get("/api/admin/users", headers=auth_headers)
        assert response.status_code == 403

    def test_update_user_role(self, client: FlaskClient, admin_auth_headers, test_user):
        """Test updating user role as admin."""
        response = client.put(
            f"/api/admin/users/{test_user.id}",
            headers=admin_auth_headers,
            json={"role": "admin"},
        )
        assert response.status_code == 200
        assert response.json["role"] == "admin"

    def test_deactivate_user(self, client: FlaskClient, admin_auth_headers, test_user):
        """Test deactivating user as admin."""
        response = client.put(
            f"/api/admin/users/{test_user.id}",
            headers=admin_auth_headers,
            json={"is_active": False},
        )
        assert response.status_code == 200
        assert response.json["is_active"] is False


class TestAdminPerformance:
    """Tests for admin system endpoints."""

    def test_get_performance(self, client: FlaskClient, admin_auth_headers):
        """Test getting performance information as admin."""
        response = client.get("/api/admin/performance", headers=admin_auth_headers)
        assert response.status_code == 200

    def test_get_performance_no_auth(self, client: FlaskClient):
        """Test getting system info without authentication."""
        response = client.get("/api/admin/performance")
        assert response.status_code == 401
