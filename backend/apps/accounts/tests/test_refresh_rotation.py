# Partly AI-generated (Claude)
"""refresh 회전을 켰을 때(`JWT_ROTATE_REFRESH_TOKENS=1`)의 서버 동작 (P28 · N52).

기본은 꺼짐이고 이 파일도 기본을 바꾸지 않는다. 켜도 되는지 판단할 근거를 테스트로 고정한다 —
결론과 앱 쪽 분석은 `docs/iter5/server-p28.md` 3절.

- 새 refresh 가 오고 옛것은 거절된다(취소 목록, `BLACKLIST_AFTER_ROTATION`).
- 회전한 refresh 로도 로그아웃 · 모든 기기 로그아웃 · 비밀번호 변경이 된다. SimpleJWT 5.3 은 회전한
  refresh 를 발급 기록(`OutstandingToken`)에 남기지 않아 모든 기기 로그아웃이 그것을 놓쳤다. 갱신 뷰가
  남긴다(`tokens.record`).
- 새 refresh 를 저장하지 않는 옛 앱(11-02 전 빌드)은 두 번째 갱신에서 로그아웃된다.
"""

from __future__ import annotations

import pytest
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from apps.common.error_messages import LOGIN_AGAIN

pytestmark = [pytest.mark.django_db, pytest.mark.integration]

PASSWORD = "Gk9-hollow-meadow-51"
NEW_PASSWORD = "Pz4-silent-harbor-83"


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user(
        email="rotate@example.com", password=PASSWORD, nickname="회전"
    )


@pytest.fixture
def rotation(monkeypatch):
    """회전을 켠다. `override_settings` 로는 안 된다 — 갱신 serializer 가 import 때 받은 `api_settings`
    객체를 계속 본다(test_logout.TestRotation 과 같은 방법)."""
    from rest_framework_simplejwt import serializers

    monkeypatch.setattr(serializers.api_settings, "ROTATE_REFRESH_TOKENS", True)
    return serializers.api_settings


def login(user) -> dict:
    response = APIClient().post(
        "/api/auth/token", {"email": user.email, "password": PASSWORD}, format="json"
    )
    assert response.status_code == 200, response.content
    return response.data


def refresh(raw: str):
    return APIClient().post("/api/auth/token/refresh", {"refresh": raw}, format="json")


def as_user(access: str) -> APIClient:
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
    return client


class TestDefaultStaysOff:
    def test_refresh_returns_only_access_and_the_same_refresh_keeps_working(self, user):
        first = login(user)["refresh"]
        for _ in range(3):
            response = refresh(first)
            assert response.status_code == 200
            assert set(response.data) == {"access"}
        assert not BlacklistedToken.objects.exists()


class TestRotationOn:
    def test_each_refresh_returns_a_new_pair_and_retires_the_old_one(self, user, rotation):
        """앱(0.14.0 11-02 이후 빌드)이 하는 것: 받은 refresh 를 저장하고 다음 갱신에 쓴다."""
        stored = login(user)["refresh"]
        seen = {stored}
        for _ in range(3):
            response = refresh(stored)
            assert response.status_code == 200, response.content
            assert set(response.data) == {"access", "refresh"}
            # 받은 access 로 바로 인증된 요청을 할 수 있다.
            assert as_user(response.data["access"]).get("/api/auth/me").status_code == 200
            old, stored = stored, response.data["refresh"]
            assert stored not in seen
            seen.add(stored)
            rejected = refresh(old)
            assert rejected.status_code == 401
            assert rejected.json()["error"]["code"] == "token_not_valid"
            assert rejected.json()["error"]["message"] == LOGIN_AGAIN

    def test_the_new_refresh_lives_fourteen_days_from_the_refresh(self, user, rotation):
        """회전한 refresh 의 만료는 갱신 시각부터 다시 센다. 쓰는 동안은 14일마다 다시 로그인하지 않는다."""
        first = RefreshToken(login(user)["refresh"])
        rotated = RefreshToken(refresh(str(first)).data["refresh"])
        assert rotated["exp"] >= first["exp"]
        assert rotated["jti"] != first["jti"]

    def test_rotated_refresh_is_recorded_as_issued(self, user, rotation):
        rotated = refresh(login(user)["refresh"]).data["refresh"]
        row = OutstandingToken.objects.get(jti=RefreshToken(rotated, verify=False)["jti"])
        assert row.user == user and row.token == rotated

    def test_logout_with_the_rotated_refresh(self, user, rotation):
        rotated = refresh(login(user)["refresh"]).data["refresh"]
        response = APIClient().post("/api/auth/logout", {"refresh": rotated}, format="json")
        assert response.status_code == 204
        assert refresh(rotated).status_code == 401

    def test_logout_with_the_already_rotated_old_refresh_is_still_204(self, user, rotation):
        """새 refresh 를 저장하지 못한 앱이 옛것으로 로그아웃해도 실패하지 않는다(이미 취소됨)."""
        old = login(user)["refresh"]
        assert refresh(old).status_code == 200
        response = APIClient().post("/api/auth/logout", {"refresh": old}, format="json")
        assert response.status_code == 204

    def test_logout_all_revokes_rotated_refresh_tokens(self, user, rotation):
        phone = refresh(login(user)["refresh"]).data
        tablet = refresh(login(user)["refresh"]).data
        response = as_user(phone["access"]).post("/api/auth/me/logout-all")
        assert response.status_code == 200
        assert response.data["revoked"] == 2
        assert refresh(phone["refresh"]).status_code == 401
        assert refresh(tablet["refresh"]).status_code == 401

    def test_password_change_logs_out_devices_that_rotated(self, user, rotation):
        phone = refresh(login(user)["refresh"]).data
        tablet = refresh(login(user)["refresh"]).data
        response = as_user(phone["access"]).post(
            "/api/auth/me/password",
            {
                "current_password": PASSWORD,
                "new_password": NEW_PASSWORD,
                "new_password_confirm": NEW_PASSWORD,
            },
            format="json",
        )
        assert response.status_code == 200, response.content
        assert refresh(tablet["refresh"]).status_code == 401
        assert refresh(phone["refresh"]).status_code == 401
        # 이 기기는 응답의 새 쌍으로 이어 간다.
        assert refresh(response.data["refresh"]).status_code == 200

    def test_without_blacklisting_the_old_refresh_keeps_working(self, user, rotation, monkeypatch):
        """`BLACKLIST_AFTER_ROTATION` 을 끄면 회전이 보안상 뜻이 없다. 설정이 켜져 있어야 하는 이유."""
        monkeypatch.setattr(rotation, "BLACKLIST_AFTER_ROTATION", False)
        old = login(user)["refresh"]
        assert refresh(old).status_code == 200
        assert refresh(old).status_code == 200


class TestWhatBreaksWhenRotationIsOn:
    """켜면 생기는 일. 막는 테스트가 아니라 문서(server-p28.md 3절)의 근거다."""

    def test_an_app_that_keeps_the_first_refresh_is_logged_out_at_the_second_refresh(
        self, user, rotation
    ):
        """11-02(cf75443) 전 빌드: 갱신 응답에서 access 만 저장한다."""
        stored = login(user)["refresh"]
        first = refresh(stored)
        assert first.status_code == 200  # 30분 뒤 첫 갱신은 된다
        second = refresh(stored)  # 다음 갱신에서 옛 refresh 를 다시 보낸다
        assert second.status_code == 401
        assert second.json()["error"]["code"] == "token_not_valid"

    def test_a_lost_refresh_response_logs_the_app_out_next_time(self, user, rotation):
        """서버는 회전했는데 응답이 앱에 닿지 않았다(지하철 · 시간 초과). 앱은 옛 refresh 를 그대로 둔다
        (`RefreshOutcome.Undecided`). 다음 갱신은 401 이고 앱은 다시 로그인하게 한다. 유예 기간이 없다."""
        stored = login(user)["refresh"]
        refresh(stored)  # 응답을 잃었다
        assert refresh(stored).status_code == 401
