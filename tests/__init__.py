"""Keep the blocking portal workaround local to the TestClient suite."""

from app.testclient_compat import apply_blocking_portal_compat_patch

apply_blocking_portal_compat_patch()
