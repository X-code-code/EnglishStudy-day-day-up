from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
import requests

from vocab_extractor.book_builder import build_profile_from_sources, parse_ecdict_exchange, parse_ecdict_translation
from vocab_extractor.ecdict_setup import init_db_from_csv_bytes
from vocab_extractor.study_db import StudyDB, format_primary_meaning
from vocab_extractor.sync_service import export_sync_payload, merge_sync_payload


SAMPLE_DICT_CSV = """word,phonetic,definition,translation,pos,collins,oxford,tag,bnc,frq,exchange,detail,audio
humiliate,hju:'milieit,cause (someone) to feel ashamed,vt. 羞辱\\nvi. 蒙羞,v:100,4,1,cet4,3000,3000,p:humiliated/d:humiliated/i:humiliating/3:humiliates,,
hibernate,'haibәneit,spend the winter in a dormant state,v. 冬眠；蛰居,v:100,2,0,cet6,9000,9000,,,
measure,'meʒә,ascertain the size or amount of,v. 测量\\nn. 措施；尺寸,v:70/n:30,5,1,zk gk cet4,400,400,p:measured/d:measured/i:measuring/s:measures,,
effect,i'fekt,a change which is a result of an action,n. 影响；效果\\nvt. 引起；实施,n:90/v:10,5,1,zk gk cet4,200,200,s:effects/p:effected,,
detect,di'tekt,discover or identify the presence of,v. 发现；探测,v:100,4,1,cet4,1200,1200,p:detected/i:detecting,,
effort,'efәt,a vigorous or determined attempt,n. 努力；成就,n:100,5,1,zk gk cet4,300,300,s:efforts,,
""".encode("utf-8")


class TestStudySystem(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.study_db_path = Path(self.tmp.name) / "study.db"
        self.ec_db_path = Path(self.tmp.name) / "ec.db"
        init_db_from_csv_bytes(SAMPLE_DICT_CSV, self.ec_db_path)
        self.db = StudyDB(self.study_db_path)

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_ecdict_parsing_and_profile_building(self) -> None:
        trans = parse_ecdict_translation("vt. 羞辱\\nvi. 蒙羞")
        self.assertEqual(trans, [{"pos": "vt.", "cn": "羞辱"}, {"pos": "vi.", "cn": "蒙羞"}])
        self.assertEqual(format_primary_meaning(trans), "vt.羞辱；vi.蒙羞")

        ex = parse_ecdict_exchange("p:humiliated/d:humiliated/i:humiliating")
        self.assertEqual(ex[0], {"label": "过去式", "value": "humiliated"})

        rich_sample = {
            "word": "humiliate",
            "phonetic0": "hjuːˈmɪlieɪt",
            "phonetic1": "hjuːˈmɪlieɪt",
            "trans": [{"pos": "vt.", "cn": "羞辱"}],
            "sentences": [{"c": "The poor boy was badly humiliated at school.", "cn": "那个可怜的男孩在学校遭受了严重的羞辱。"}],
            "phrases": [{"c": "humiliate oneself", "cn": "自取其辱"}],
            "etymology": [{"d": "humili低的 + ate表动词 → 羞辱"}],
            "synos": [{"pos": "vt.", "cn": "羞辱", "ws": ["shame", "embarrass"]}],
            "relWords": {"root": "humil", "rels": [{"pos": "n.", "words": [{"c": "humiliation", "cn": "耻辱"}]}]},
        }
        prof = build_profile_from_sources("humiliate", None, rich_sample)
        self.assertEqual(prof["root_mnemonic"], "humili低的 + ate表动词 → 羞辱")
        self.assertEqual(len(prof["sentences"]), 1)
        self.assertEqual(prof["derivatives"][0]["words"][0]["word"], "humiliation")

    def test_study_session_lifecycle_and_chop_reopen(self) -> None:
        self.db.create_book("zsb", "专升本测试", category="built_in")
        self.db.create_book("exam", "试卷生词本", category="exam")

        for idx, (w, cn) in enumerate(
            [
                ("humiliate", "vt. 羞辱"),
                ("hibernate", "v. 冬眠"),
                ("measure", "v. 测量"),
                ("effect", "n. 影响"),
                ("detect", "v. 发现"),
                ("effort", "n. 努力"),
            ]
        ):
            self.db.upsert_word_profile(
                {
                    "word": w,
                    "display_word": w,
                    "phonetic_us": "test",
                    "trans": [{"pos": "", "cn": cn}],
                    "sentences": [{"en": f"Test sentence for {w}.", "cn": "测试例句"}],
                }
            )
            self.db.add_word_to_book("zsb", w, order_index=idx)

        # 1. New session returns words with 4 options (1 correct + 3 distractors)
        sess = self.db.build_study_session("zsb", mode="new", group_size=10)
        self.assertEqual(sess["group_size"], 6)
        first = sess["words"][0]
        self.assertEqual(len(first["options"]), 4)
        self.assertEqual(sum(1 for o in first["options"] if o["is_correct"]), 1)

        # 2. Pass clean -> schedules review, no longer new
        self.db.record_word_result("measure", "pass_clean", mode="new")
        self.db.record_word_result("effect", "pass_with_errors", mode="new")
        # Pass with errors goes into wrong book
        eff = self.db.get_word_detail("effect")
        self.assertTrue(eff["in_wrong_book"])
        self.assertEqual(eff["status"], "learning")

        # 3. Chop word, then re-import it in an exam paper -> reopens for learning!
        self.db.record_word_result("detect", "chop", mode="new")
        self.assertEqual(self.db.get_word_detail("detect")["status"], "chopped")
        self.db.add_word_to_book(
            "exam",
            "detect",
            source_sentence="We must detect subtle errors.",
            source_sentence_cn="我们必须察觉细微的错误。",
            reopen_if_chopped=True,
        )
        det = self.db.get_word_detail("detect")
        self.assertEqual(det["status"], "learning")
        self.assertTrue(det["in_wrong_book"])

        # Exam sentence takes priority in book_words query
        exam_words = self.db.get_book_words("exam")["items"]
        self.assertEqual(exam_words[0]["sentences"][0]["en"], "We must detect subtle errors.")
        self.assertTrue(exam_words[0]["sentences"][0]["from_exam"])

    def test_bidirectional_lan_sync_merge(self) -> None:
        self.db.create_book("exam", "试卷生词本", category="exam")
        self.db.upsert_word_profile(
            {
                "word": "humiliate",
                "display_word": "humiliate",
                "trans": [{"pos": "vt.", "cn": "羞辱"}],
            }
        )
        self.db.add_word_to_book("exam", "humiliate")
        self.db.record_word_result("humiliate", "pass_clean", mode="new")

        # Simulate phone sync payload with newer timestamp + new exam word
        phone_payload = {
            "books": [{"id": "exam", "name": "试卷生词本", "description": "", "category": "exam", "created_at": "2026-12-01 10:00:00", "updated_at": "2026-12-01 10:00:00"}],
            "word_profiles": [
                {"word": "sibling", "display_word": "sibling", "trans": [{"pos": "n.", "cn": "兄弟姊妹"}], "updated_at": "2026-12-01 12:00:00"}
            ],
            "book_words": [
                {"book_id": "exam", "word": "sibling", "order_index": 1, "source_sentence": "My younger siblings.", "source_sentence_cn": "我的弟弟妹妹。", "source_image": "p1.jpg"}
            ],
            "user_word_state": [
                {"word": "humiliate", "status": "mastered", "reps": 5, "lapses": 0, "ease_factor": 2.6, "interval_days": 25.0, "due_at": "2026-12-26 12:00:00", "last_reviewed_at": "2026-12-01 12:00:00", "wrong_count": 0, "in_wrong_book": 0, "starred": 1, "updated_at": "2099-01-01 00:00:00"}
            ],
            "daily_logs": [],
        }
        stats = merge_sync_payload(self.db, phone_payload)
        self.assertEqual(stats["merged_words"], 1)
        self.assertEqual(stats["merged_states"], 1)
        hum = self.db.get_word_detail("humiliate")
        self.assertEqual(hum["status"], "mastered")
        self.assertTrue(hum["starred"])
        sib = self.db.get_word_detail("sibling")
        self.assertIsNotNone(sib)
        exported = export_sync_payload(self.db)
        self.assertGreaterEqual(len(exported["user_word_state"]), 1)

    def test_rhythm_streak_and_book_reset(self) -> None:
        self.db.create_book("b1", "核心词汇", category="built_in")
        self.db.upsert_word_profile({"word": "measure", "display_word": "measure", "trans": [{"pos": "v.", "cn": "测量"}]})
        self.db.add_word_to_book("b1", "measure", order_index=0)
        self.db.set_setting("active_book_id", "b1")

        # Mark learned and starred
        self.db.toggle_star("measure")
        self.db.record_word_result("measure", "pass_with_errors", mode="new")

        dash = self.db.get_dashboard("b1")
        self.assertEqual(dash["today"]["streak_days"], 1)
        self.assertEqual(len(dash["today"]["recent_7"]), 7)
        self.assertTrue(dash["today"]["recent_7"][-1]["active"])

        # Reset book progress -> clears learning state & keeps star
        self.db.reset_book_progress("b1")
        detail = self.db.get_word_detail("measure")
        self.assertEqual(detail["status"], "new")
        self.assertFalse(detail["in_wrong_book"])
        self.assertTrue(detail["starred"])


if __name__ == "__main__":
    unittest.main()
