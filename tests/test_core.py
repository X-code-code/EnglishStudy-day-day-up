from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from PIL import Image

from vocab_extractor.cleaner import clean_and_deduplicate, clean_word_text
from vocab_extractor.cli import resolve_output_path
from vocab_extractor.dictionary import DictionaryService
from vocab_extractor.ecdict_setup import init_db_from_csv_bytes
from vocab_extractor.exporter import VocabRecord, format_wordbook_txt
from vocab_extractor.extractor import (
    ExtractedMark,
    _parse_json_response,
    is_vision_model_id,
    sort_vision_models,
)
from vocab_extractor.image_utils import prepare_image_data_url


SAMPLE_CSV = """word,phonetic,definition,translation,pos,collins,oxford,tag,bnc,frq,exchange,detail,audio
run,rʌn,move at a speed faster than a walk,v. 跑；运行\\nn. 奔跑,v:60/n:40,5,1,zk gk cet4,100,100,p:ran/d:run/i:running/3:runs,,
go,ɡəʊ,move from one place to another,v. 去；走；进行,v:100,5,1,zk gk,10,10,p:went/d:gone/i:going/3:goes,,
went,went,past tense of go,go的过去式,v:100,0,0,,20,20,0:go/1:p,,
study,'stʌdi,devote time and attention to acquiring knowledge,v. 学习；研究\\nn. 书房；研究,v:60/n:40,5,1,zk gk,80,80,p:studied/d:studied/i:studying/3:studies,,
studied,'stʌdid,done with deliberate care,"a. 有计划的, 慎重的",a:100,1,0,,5000,5000,0:study/1:dp,,
ubiquitous,juːˈbɪkwɪtəs,present everywhere,adj. 普遍存在的；无处不在的,a:100,2,0,gre toefl,5000,5000,,,
ambiguous,æmˈbɪɡjuəs,open to more than one interpretation,adj. 模棱两可的；含糊不清的,a:100,3,1,cet6 ielts,4000,4000,,,
give,ɡɪv,freely transfer the possession of,v. 给；提供,v:100,5,1,zk gk,50,50,p:gave/d:given/i:giving/3:gives,,
term,tɜːm,a word or phrase used to describe a thing,n. 术语；条款；学期,n:100,5,1,zk gk,200,200,s:terms,,
""".encode("utf-8")


class TestVocabExtractorCore(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test_ecdict.db"
        init_db_from_csv_bytes(SAMPLE_CSV, self.db_path)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_clean_and_deduplicate(self) -> None:
        self.assertEqual(clean_word_text("  “ubiquitous,” "), "ubiquitous")
        self.assertEqual(clean_word_text("well - known."), "well-known")
        self.assertEqual(clean_word_text("student's"), "student")

        marks = [
            ExtractedMark(text="UBIQUITOUS,", mark_type="circle", source_image="p1.jpg"),
            ExtractedMark(text="running.", mark_type="underline", source_image="p1.jpg"),
            ExtractedMark(text="ubiquitous", mark_type="underline", source_image="p1.jpg"),
            ExtractedMark(text="12345", mark_type="circle", source_image="p1.jpg"),
        ]
        cands, rejected = clean_and_deduplicate(marks, deduplicate=True)
        self.assertEqual([c.cleaned for c in cands], ["ubiquitous", "running"])
        self.assertEqual(len(rejected), 1)
        self.assertEqual(rejected[0].text, "12345")

    def test_parse_json_response(self) -> None:
        raw = '```json\n{"items": [{"text": "ubiquitous", "mark_type": "circle", "uncertain": false}]}\n```'
        items = _parse_json_response(raw)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["text"], "ubiquitous")

    def test_dictionary_lookup_modes(self) -> None:
        svc = DictionaryService(self.db_path, online_fallback=False)
        try:
            # Exact
            e1 = svc.lookup("ubiquitous")
            self.assertEqual(e1.match_type, "exact")
            self.assertIn("普遍存在", e1.translation)

            # Lemma via exchange table (running -> run, ran -> run)
            e2 = svc.lookup("running")
            self.assertEqual(e2.match_type, "lemma")
            self.assertEqual(e2.matched_word, "run")

            e3 = svc.lookup("ran")
            self.assertEqual(e3.match_type, "lemma")
            self.assertEqual(e3.matched_word, "run")

            # Phrase split (in terms of -> terms -> term)
            e4 = svc.lookup("in terms of")
            self.assertEqual(e4.match_type, "phrase_split")
            self.assertIn("term", e4.translation)

            # Fuzzy match (ambigous -> ambiguous)
            e5 = svc.lookup("ambigous")
            self.assertEqual(e5.match_type, "fuzzy")
            self.assertEqual(e5.matched_word, "ambiguous")

            # Not found
            e6 = svc.lookup("zzzznonexistent")
            self.assertEqual(e6.match_type, "not_found")

            # Inflected exact hit enriches base lemma meaning (went -> go, studied -> study)
            e7 = svc.lookup("went")
            self.assertEqual(e7.base_lemma, "go")
            self.assertIn("去", e7.base_translation)

            e8 = svc.lookup("studied")
            self.assertEqual(e8.base_lemma, "study")
            self.assertIn("学习", e8.base_translation)
        finally:
            svc.close()

    def test_resolve_output_path_no_overwrite(self) -> None:
        img = Path(self.tmp.name) / "p1.jpg"
        img.touch()
        p1 = resolve_output_path(None, img)
        self.assertEqual(p1.name, "生词本.txt")
        p1.write_text("first", encoding="utf-8")

        p2 = resolve_output_path(None, img)
        self.assertEqual(p2.name, "生词本_2.txt")
        p2.write_text("second", encoding="utf-8")

        p3 = resolve_output_path(None, img)
        self.assertEqual(p3.name, "生词本_3.txt")

    def test_inflected_export_formatting(self) -> None:
        svc = DictionaryService(self.db_path, online_fallback=False)
        try:
            marks = [
                ExtractedMark(text="went", mark_type="underline", source_image="exam.jpg"),
                ExtractedMark(text="studied", mark_type="circle", source_image="exam.jpg"),
            ]
            cands, rejected = clean_and_deduplicate(marks)
            records = [VocabRecord(candidate=c, entry=svc.lookup(c.cleaned)) for c in cands]
            txt = format_wordbook_txt(records, rejected, ["exam.jpg"], "bailian / qwen-vl-plus")
            self.assertIn("1. went  (原形: go)", txt)
            self.assertIn("释义: v. 去；走；进行", txt)
            self.assertIn("说明: go的过去式", txt)
            self.assertIn("2. studied  (原形: study)", txt)
            self.assertIn("原形释义: v. 学习；研究", txt)
            self.assertIn("本词释义: a. 有计划的", txt)
        finally:
            svc.close()

    def test_image_resize_and_export(self) -> None:
        img_path = Path(self.tmp.name) / "big.png"
        Image.new("RGB", (3200, 2400), color=(255, 255, 255)).save(img_path)
        data_url, (w, h) = prepare_image_data_url(img_path, max_side=1600)
        self.assertTrue(data_url.startswith("data:image/jpeg;base64,"))
        self.assertEqual((w, h), (1600, 1200))

        svc = DictionaryService(self.db_path, online_fallback=False)
        try:
            marks = [
                ExtractedMark(text="running", mark_type="underline", source_image="exam.jpg"),
                ExtractedMark(text="ambigous", mark_type="circle", source_image="exam.jpg"),
                ExtractedMark(text="zzzzword", mark_type="circle", source_image="exam.jpg"),
            ]
            cands, rejected = clean_and_deduplicate(marks)
            records = [VocabRecord(candidate=c, entry=svc.lookup(c.cleaned)) for c in cands]
            txt = format_wordbook_txt(records, rejected, ["exam.jpg"], "bailian / qwen-vl-plus")
            self.assertIn("1. running  (原形: run)", txt)
            self.assertIn("【待确认列表】", txt)
            self.assertIn("ambigous -> ambiguous", txt)
            self.assertIn("【未命中词表】", txt)
            self.assertIn("zzzzword", txt)
        finally:
            svc.close()


    def test_vision_model_filtering_and_sorting(self) -> None:
        raw = [
            "qwen-turbo",
            "text-embedding-v3",
            "wanx-v1",
            "qwen2.5-vl-7b-instruct",
            "qwen-vl-max",
            "qwen-vl-plus",
            "qwen-vl-ocr",
            "qwen-omni-turbo",
            "qvq-72b-preview",
            "qwen3-vl-plus",
            "qwen2.5vl:7b",
            "cosyvoice-v1",
        ]
        vision = [m for m in sort_vision_models(raw) if is_vision_model_id(m)]
        self.assertEqual(
            vision[:3],
            ["qwen-vl-plus", "qwen-vl-max", "qwen2.5-vl-7b-instruct"],
        )
        self.assertIn("qwen3-vl-plus", vision)
        self.assertIn("qwen2.5vl:7b", vision)
        # Stream-only / non-chat / specialized OCR models excluded
        self.assertNotIn("qvq-72b-preview", vision)
        self.assertNotIn("qwen-omni-turbo", vision)
        self.assertNotIn("qwen-vl-ocr", vision)
        self.assertNotIn("qwen-turbo", vision)
        self.assertNotIn("text-embedding-v3", vision)
        self.assertNotIn("wanx-v1", vision)
        self.assertNotIn("cosyvoice-v1", vision)


if __name__ == "__main__":
    unittest.main()
