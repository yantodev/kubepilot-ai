from kubepilot.security.auth import _roles


def test_keycloak_client_roles_are_scoped_to_configured_client():
    payload = {
        "realm_access": {"roles": ["viewer"]},
        "resource_access": {
            "kubepilot-api": {"roles": ["operator"]},
            "another-api": {"roles": ["admin"]},
        },
    }

    assert _roles(payload, "kubepilot-api") == frozenset({"viewer", "operator"})


def test_client_roles_are_not_inferred_without_explicit_client_id():
    payload = {"resource_access": {"another-api": {"roles": ["admin"]}}}

    assert _roles(payload, "") == frozenset()


def test_malformed_keycloak_role_claims_fail_closed():
    payload = {
        "realm_access": {"roles": "admin"},
        "resource_access": {"kubepilot-api": {"roles": {"admin": True}}},
        "groups": "kubepilot-admins",
    }

    assert _roles(payload, "kubepilot-api") == frozenset()
