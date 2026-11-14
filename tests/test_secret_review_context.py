import hashlib
import unittest

from scripts.secret_review_context import MAX_ARTIFACT_BYTES, digest_context


class SecretReviewContextTests(unittest.TestCase):
    def test_confirmed_checksum_context_does_not_hide_candidates(self):
        data = b'independently reviewed artifact bytes'
        checksum = hashlib.sha256(data).hexdigest()
        self.assertEqual(digest_context(checksum, data, 'sha256'), 'MATCHES_SUPPLIED_ARTIFACT_DIGEST')
        self.assertEqual(digest_context(checksum, b'different bytes', 'sha256'), 'REVIEW_REQUIRED')
        self.assertEqual(digest_context('a' * 64, data, 'sha256'), 'REVIEW_REQUIRED')
        self.assertEqual(digest_context(checksum.upper(), data, 'sha256'), 'REVIEW_REQUIRED')

    def test_invalid_and_oversized_inputs_are_not_classified(self):
        checksum = hashlib.md5(b'artifact').hexdigest()
        self.assertEqual(digest_context(checksum, b'artifact', 'md5'), 'MATCHES_SUPPLIED_ARTIFACT_DIGEST')
        for candidate, content, algorithm in [(checksum, b'other', 'md5'), ('b'*64, b'data', 'sha1'),
                                               (None, b'data', 'sha256'), ('a'*64, 'data', 'sha256'),
                                               ('a'*64, b'x' * (MAX_ARTIFACT_BYTES + 1), 'sha256')]:
            with self.subTest(algorithm=algorithm):
                self.assertEqual(digest_context(candidate, content, algorithm), 'REVIEW_REQUIRED')


if __name__ == '__main__': unittest.main()
