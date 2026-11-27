"""Access tokens: the ones this server issues for development, and Supabase's."""
import time
from dataclasses import replace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app.auth import Auth, AuthError, bearer
from app.config import Config

DEV = replace(Config.from_env(), auth_mode="dev", dev_auth_secret="a-test-secret-that-is-long-enough-to-sign")
SUPA = replace(DEV, auth_mode="supabase", supabase_url="https://example.supabase.co",
               supabase_jwt_secret="the-projects-legacy-shared-secret-32b")


def test_a_dev_token_names_its_user_and_survives_a_round_trip():
    auth = Auth(DEV)
    token, user = auth.issue_dev("  Ada  ")
    assert user.name == "Ada" and len(user.id) == 36
    assert auth.verify(token) == user
    # Signing in again as an existing account keeps the id.
    again, same = auth.issue_dev("Ada", user.id)
    assert same.id == user.id and auth.verify(again).id == user.id


def test_bad_dev_tokens_are_refused_with_a_reason_a_person_can_read():
    auth = Auth(DEV)
    token, _ = auth.issue_dev("Ada")
    with pytest.raises(AuthError, match="Sign in first"):
        auth.verify(None)
    with pytest.raises(AuthError, match="not valid"):
        auth.verify(token[:-2] + "xx")                                    # tampered
    with pytest.raises(AuthError, match="not valid"):
        auth.verify(jwt.encode({"sub": "u1", "iss": "fortirl-dev"}, "some-other-secret-that-is-also-long-enough", algorithm="HS256"))
    old = jwt.encode({"sub": "u1", "iss": "fortirl-dev", "exp": int(time.time()) - 5}, DEV.dev_auth_secret, algorithm="HS256")
    with pytest.raises(AuthError, match="expired"):
        auth.verify(old)
    with pytest.raises(AuthError, match="not valid"):
        auth.verify("not-a-token")


def test_a_production_server_does_not_hand_out_tokens_or_accept_dev_ones():
    dev_token, _ = Auth(DEV).issue_dev("Ada")
    prod = Auth(SUPA, jwks=object())
    with pytest.raises(AuthError):
        prod.issue_dev("Mallory")
    with pytest.raises(AuthError):
        prod.verify(dev_token)


def supa_claims(**over):
    return {"sub": "0b6f0a52-1111-4222-8333-444455556666", "aud": "authenticated", "email": "ada@example.com",
            "exp": int(time.time()) + 600, "user_metadata": {"name": "Ada L"}, **over}


def test_a_supabase_token_signed_with_the_shared_secret():
    auth = Auth(SUPA, jwks=object())
    user = auth.verify(jwt.encode(supa_claims(), SUPA.supabase_jwt_secret, algorithm="HS256"))
    assert user.id == "0b6f0a52-1111-4222-8333-444455556666" and user.email == "ada@example.com" and user.name == "Ada L"
    with pytest.raises(AuthError):                                         # meant for something else
        auth.verify(jwt.encode(supa_claims(aud="anon"), SUPA.supabase_jwt_secret, algorithm="HS256"))
    with pytest.raises(AuthError):
        auth.verify(jwt.encode(supa_claims(), "the-wrong-secret-entirely-and-long-enough", algorithm="HS256"))
    with pytest.raises(AuthError):                                         # this project has no shared secret
        Auth(replace(SUPA, supabase_jwt_secret=None), jwks=object()).verify(
            jwt.encode(supa_claims(), SUPA.supabase_jwt_secret, algorithm="HS256"))


class FakeKeys:
    """Stands in for the project's published signing keys."""
    def __init__(self, public_key):
        self.key = public_key

    def get_signing_key_from_jwt(self, token):
        return self


def test_a_supabase_token_signed_with_the_projects_private_key():
    mine, theirs = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    auth = Auth(SUPA, jwks=FakeKeys(mine.public_key()))
    assert auth.verify(jwt.encode(supa_claims(), mine, algorithm="ES256")).email == "ada@example.com"
    with pytest.raises(AuthError):
        auth.verify(jwt.encode(supa_claims(), theirs, algorithm="ES256"))
    with pytest.raises(AuthError):
        auth.verify(jwt.encode(supa_claims(exp=int(time.time()) - 1), mine, algorithm="ES256"))
    with pytest.raises(AuthError):                                         # a token with no signature at all
        auth.verify(jwt.encode(supa_claims(), None, algorithm="none"))


def test_reading_the_authorization_header():
    assert bearer("Bearer abc.def") == "abc.def"
    assert bearer("bearer  abc ") == "abc"
    assert bearer("Basic abc") is None and bearer("Bearer ") is None and bearer(None) is None
