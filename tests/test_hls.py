from __future__ import annotations

import unittest

from space_harvester.hls import PlaylistError, parse_playlist


PLAYLIST = """#EXTM3U
#EXT-X-VERSION:7
#EXT-X-PLAYLIST-TYPE:VOD
#EXT-X-MEDIA-SEQUENCE:42
#EXT-X-MAP:URI="init.mp4?token=secret"
#EXTINF:2.000,
chunk-42.m4s?token=secret
#EXT-X-BYTERANGE:120@0
#EXTINF:2.000,
chunk-43.m4s?token=secret
#EXT-X-ENDLIST
"""


class PlaylistTests(unittest.TestCase):
    def test_identity_excludes_signed_query_and_uses_sequence(self) -> None:
        playlist = parse_playlist(PLAYLIST, "https://media.example/live.m3u8?signature=abc")
        media = [segment for segment in playlist.segments if segment.kind == "media"]
        self.assertEqual([segment.filename for segment in media], ["000000.m4s", "000001.m4s"])
        self.assertIn("media:42:/chunk-42.m4s:2.000000:", media[0].identity)
        self.assertIn("media:43:/chunk-43.m4s:2.000000:120@0", media[1].identity)
        self.assertNotIn("secret", playlist.identity)
        self.assertNotIn("token", playlist.normalized_text)
        self.assertIn('segments/init-000.mp4', playlist.normalized_text)

    def test_changed_signed_url_reconciles_to_same_identity(self) -> None:
        changed = PLAYLIST.replace("secret", "renewed")
        first = parse_playlist(PLAYLIST, "https://media.example/live.m3u8?signature=abc")
        second = parse_playlist(changed, "https://media.example/live.m3u8?signature=def")
        self.assertEqual(first.identity, second.identity)

    def test_rejects_master_and_encrypted_playlist(self) -> None:
        with self.assertRaises(PlaylistError):
            parse_playlist("#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nvariant.m3u8\n", "https://example/a")
        with self.assertRaises(PlaylistError):
            parse_playlist("#EXTM3U\n#EXT-X-KEY:METHOD=AES-128,URI=\"key\"\n", "https://example/a")

