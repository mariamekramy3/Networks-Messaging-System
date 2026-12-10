import os
import shutil
import tempfile

# Must happen BEFORE importing anything from `server`
_tmp_dir = tempfile.mkdtemp(prefix="msgtest_")
os.environ["NETWORKS_DB_PATH"] = os.path.join(_tmp_dir, "test.db")

import pytest  # noqa: E402

from server.database import init_db  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _test_database():
    init_db()  # fresh, isolated database for the whole test run
    yield
    shutil.rmtree(_tmp_dir, ignore_errors=True)