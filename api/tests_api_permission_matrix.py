"""A behavioural snapshot of who may reach each API endpoint.

Permission classes on the API are being rewired to consult the capability
registry, so that a super-admin's per-user grant or revoke binds on the API and
not only on the web. The rewiring must not move anybody's *default* access: a
user with no ``UserPermission`` rows has to see exactly what they saw before.

Reasoning about that one permission class at a time is how it goes wrong —
``IsFinanceOrAbove`` alone guards eight viewsets, and the write tuple is often
different from the read tuple on the same class. So this test does not reason.
It drives every registered router endpoint with every role and records the
status code, then asserts the whole matrix is unchanged.

The matrix lives in ``api/fixtures/api_permission_matrix.json``, recorded from
the code as it stood *before* the rewiring. Regenerate it only when a change of
default access is intended, and say so in the commit:

    RECORD_API_MATRIX=1 DJANGO_DEBUG=True python manage.py test \
        api.tests_api_permission_matrix

**403 vs 400 is the signal.** An empty POST that passes the permission layer
fails validation with 400 (or occasionally 201 for a model with no required
fields); one that does not reaches 403. Both are recorded verbatim rather than
collapsed to a boolean, because a 401/404/405 drifting into a 403 is exactly
the kind of silent change this exists to catch.
"""
import json
import os
from pathlib import Path

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from core.models import UserProfile

MATRIX_PATH = Path(__file__).resolve().parent / 'fixtures' / 'api_permission_matrix.json'
RECORDING = os.environ.get('RECORD_API_MATRIX') == '1'

#: Endpoints whose POST has side effects we do not want in a permission probe,
#: or which are not ModelViewSets. Reads are still probed for all of them.
POST_SKIP = frozenset({'profile'})


def _registered_prefixes():
    """Router prefixes, read from the real router rather than a hand-written list."""
    from api.urls import router
    return sorted(prefix for prefix, _viewset, *_ in router.registry)


@override_settings(SECURE_SSL_REDIRECT=False)
class ApiPermissionMatrixTests(TestCase):
    """Drives every endpoint as every role and pins the resulting status codes."""

    @classmethod
    def setUpTestData(cls):
        cls.users = {}
        for role, _label in UserProfile.ROLE_CHOICES:
            user = User.objects.create_user(
                f'matrix_{role}', f'matrix_{role}@example.com', 'probe-pass-123')
            UserProfile.objects.create(user=user, role=role)
            cls.users[role] = user

    def _probe(self):
        matrix = {}
        for prefix in _registered_prefixes():
            for role, user in sorted(self.users.items()):
                client = APIClient()
                # A 500 must be recorded, not raised — a crash that moves to a
                # 403 (or back) is a behaviour change like any other.
                client.raise_request_exception = False
                client.force_authenticate(user=user)
                url = f'/api/{prefix}/'
                matrix[f'GET {prefix} {role}'] = client.get(url).status_code
                if prefix not in POST_SKIP:
                    matrix[f'POST {prefix} {role}'] = client.post(
                        url, {}, format='json').status_code
        return matrix

    def test_default_access_per_role_is_unchanged(self):
        observed = self._probe()

        if RECORDING:
            MATRIX_PATH.parent.mkdir(parents=True, exist_ok=True)
            MATRIX_PATH.write_text(
                json.dumps(observed, indent=2, sort_keys=True) + '\n',
                encoding='utf-8')
            self.skipTest(f'Recorded {len(observed)} entries to {MATRIX_PATH}')

        self.assertTrue(
            MATRIX_PATH.exists(),
            f'{MATRIX_PATH} is missing. Record it with '
            f'RECORD_API_MATRIX=1 python manage.py test '
            f'api.tests_api_permission_matrix')
        expected = json.loads(MATRIX_PATH.read_text(encoding='utf-8'))

        drifted = []
        for key in sorted(set(expected) | set(observed)):
            was, now = expected.get(key), observed.get(key)
            if was != now:
                drifted.append(f'  {key}: was {was}, now {now}')
        self.assertEqual(
            drifted, [],
            'API access changed for these endpoint/role pairs. If the change is '
            'intended, re-record the matrix and justify it:\n' + '\n'.join(drifted))
