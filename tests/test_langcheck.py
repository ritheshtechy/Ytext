"""Answers must be in the right language: checked by alphabet, with a retry on another model when not."""
from fastapi.testclient import TestClient

from ytext import langcheck as L, server

TA = "கேரளா எப்போதும் சர்வதேச வர்த்தக பாதையில் மிக முக்கியமான பகுதியாக இருந்து வருகிறது. ஆனால் இங்குள்ள மக்கள் அந்த வர்த்தகத்தின் பகுதியாக இருந்ததில்லை."
TE = "కేరళ ఎప్పుడూ అంతర్జాతీయ వాణిజ్య మార్గంలో చాలా ముఖ్యమైన భాగంగా ఉండేది. కానీ ఇక్కడి పౌరులు ఎప్పుడూ ఆ వాణిజ్యంలో భాగం కాదు."
ML = "കേരളം എല്ലായ്പ്പോഴും അന്താരാഷ്ട്ര വ്യാപാര പാതയിലെ വളരെ പ്രധാനപ്പെട്ട ഭാഗമായിരുന്നു. എന്നാൽ ഇവിടത്തെ പൗരന്മാർ ആ വ്യാപാരത്തിന്റെ ഭാഗമായിരുന്നില്ല."
EN = "Kerala has always been a very important component on the international trade route. But the citizens here were never a part of that trade."


def test_translation_must_be_in_the_target_language():
    assert L.check_translation("Tamil", "## " + TA)
    assert not L.check_translation("Tamil", "## ⟦1⟧" + EN + "⟦/1⟧")   # the bug from the screenshot
    assert not L.check_translation("Tamil", TE)                      # Telugu is not Tamil
    assert L.check_translation("Telugu", TE) and L.check_translation("telugu", TE)
    assert L.check_translation("Tamil", TA + " Market Feed startup founder 2020")  # technical terms are fine
    assert L.check_translation("English", EN) and not L.check_translation("English", ML)
    assert L.check_translation("Chinese (Simplified)", "光合作用是植物利用光能把二氧化碳和水转化为糖类并释放氧气的过程。")
    assert L.check_translation("Japanese", "光合成は植物が光のエネルギーを使って糖を作るしくみです。とても大切です。")
    assert L.check_translation("Korean", "광합성은 식물이 빛 에너지를 이용해 당을 만드는 과정입니다. 매우 중요합니다.")
    assert L.check_translation("Hindi", "प्रकाश संश्लेषण वह प्रक्रिया है जिससे पौधे सूर्य के प्रकाश को ऊर्जा में बदलते हैं।")
    assert L.check_translation("Klingon", EN)     # unknown language: not judged
    assert L.check_translation("Tamil", "OK")      # too short to judge


def test_notes_stay_in_the_videos_language_and_complete():
    src = (ML + " ") * 4
    assert L.check_notes(src, "## വ്യാപാരം\n- " + "\n- ".join([ML] * 3))
    assert not L.check_notes(src, "## Trade\n- " + "\n- ".join([EN] * 3))     # answered in English
    assert not L.check_notes(src, "## വ്യാപാരം\n- കേരളം.")                   # a summary, not the full content
    assert L.check_notes("um hello", "Hello.")                                 # tiny parts: no length judgement


def test_server_retries_another_model_when_the_language_is_wrong(fake_gemini):
    replies, sent = fake_gemini
    ok = lambda t: {"candidates": [{"content": {"parts": [{"text": t}]}, "finishReason": "STOP"}]}
    c = TestClient(server.app)
    body = {"task": "translate_text", "to": "Tamil", "text": "## " + ML}
    replies["gemini-3.0-flash"] = [ok("## " + EN)]          # wrong language: thrown away
    replies["gemini-3.0-flash-lite"] = [ok("## " + TA)]
    assert c.post("/api/task", json=body).json()["text"] == "## " + TA
    assert sent == ["gemini-3.0-flash", "gemini-3.0-flash-lite"]
    # every model wrong: a clear message, never the wrong text
    replies["gemini-3.0-flash"] = [ok(EN)]
    replies["gemini-3.0-flash-lite"] = [ok(TE)]
    r = c.post("/api/task", json=body)
    assert r.status_code == 503 and r.json()["detail"] == "busy"   # never the wrong text; the app asks again quietly
    server._cooldown.clear()
    # AI-mode notes in English for a Malayalam video are rejected the same way
    replies["gemini-3.0-flash"] = [ok("## Notes\n- " + EN * 3)]
    replies["gemini-3.0-flash-lite"] = [ok("## കുറിപ്പ്\n- " + ML * 3)]
    r = c.post("/api/task", json={"task": "readable", "text": (ML + " ") * 3})
    assert r.status_code == 200 and "കേരളം" in r.json()["text"]


def test_no_line_left_in_the_original_language():
    mixed = "## வரலாற்று பின்னணியும் பயணமும்\n### கேரளத്തിന്റെ അന്താരാഷ്ട്ര വ്യാപാര பின்னணி\n- " + TA + "\n- " + TA
    assert L.check_translation("Tamil", mixed, ML)              # one leftover line of four: accepted, then repaired
    assert not L.check_translation("Tamil", "\n".join(["- " + ML] * 3 + ["- " + TA]), ML)  # mostly untranslated
    assert L.check_translation("Tamil", "## " + TA + "\n- " + TA, ML)
    assert L.check_translation("English", EN, ML) and not L.check_translation("English", ML + "\n" + ML + "\n" + EN, ML)


def test_tidy_removes_copied_brackets_only():
    assert L.tidy("ஒரு ⟦Startup Founder⟧-ம் ⟦3⟧முக்கிய⟦/3⟧") == "ஒரு Startup Founder-ம் ⟦3⟧முக்கிய⟦/3⟧"


def test_leftover_words_are_repaired(fake_gemini):
    replies, sent = fake_gemini
    ok = lambda t: {"candidates": [{"content": {"parts": [{"text": t}]}, "finishReason": "STOP"}]}
    leaky = "## " + TA + "\n- இവിടത്തെ குடிமக்கள் " + TA + " കൂടിയാണ്"
    assert L.leftover_words(leaky, ML, "Tamil") == ["இവിടത്തെ", "കൂടിയാണ്"]
    # the AI is asked for just the leftover words, and they are swapped in
    replies["gemini-3.0-flash"] = [ok(leaky), ok("இവിടത്തെ = இங்குள்ள\nകൂടിയാണ് = கூட")]
    c = TestClient(server.app)
    body = {"task": "translate_text", "to": "Tamil", "text": "## " + ML + "\n- " + ML}
    assert c.post("/api/task", json=body).json()["text"] == "## " + TA + "\n- இங்குள்ள குடிமக்கள் " + TA + " கூட"
    # if the AI doesn't help, the words are at least written in Tamil letters
    replies["gemini-3.0-flash"] = [ok(leaky), ok("sorry")]
    out = c.post("/api/task", json=body).json()["text"]
    assert L.leftover_words(out, ML, "Tamil") == [] and "இவிடத்தெ" in out


def test_leftovers_in_any_wrong_alphabet():
    assert L.leftover_words("- এখানকার குடிமக்கள் " + TA, ML, "Tamil") == ["এখানকার"]          # stray Bengali
    assert L.leftover_words("- ஒரு Startup Founder-ம் " + TA, ML, "Tamil") == []                 # English terms are fine
    assert L.leftover_words(EN + " കൂടിയാണ്", ML, "English") == ["കൂടിയാണ്"]
    assert L.leftover_words("光合作用是植物利用光能的过程 Market Feed", EN, "Chinese") == []


def test_transliterate_between_indian_alphabets():
    assert L.transliterate("ഇവിടെ", "Tamil") == "இவிடெ"
    assert L.transliterate("कमल", "Telugu") == "కమల"
    assert L.transliterate("hello", "Tamil") == "hello" and L.transliterate("ഇവിടെ", "English") == "ഇവിടെ"


def test_line_translation_with_a_leftover_line_is_repaired(fake_gemini):
    replies, sent = fake_gemini
    ok = lambda t: {"candidates": [{"content": {"parts": [{"text": t}]}, "finishReason": "STOP"}]}
    src = "\n".join(f"{i}|{ML}" for i in range(4))
    answer = "\n".join([f"0|{TA}", f"1|{TA}", "2|ഇവിടെ നല്ലത്", f"3|{TA}"])
    replies["gemini-3.0-flash"] = [ok(answer), ok("ഇവിടെ = இங்கே\nനല്ലത് = நல்லது")]
    out = TestClient(server.app).post("/api/task", json={"task": "translate_lines", "to": "Tamil", "text": src}).json()["text"]
    assert "2|இங்கே நல்லது" in out and L.leftover_words(out, src, "Tamil") == []


def test_word_repair_must_be_in_the_target_alphabet(fake_gemini):
    replies, sent = fake_gemini
    ok = lambda t: {"candidates": [{"content": {"parts": [{"text": t}]}, "finishReason": "STOP"}]}
    src = "\n".join(f"{i}|{ML}" for i in range(4))
    answer = "\n".join([f"0|{TA}", f"1|{TA}", f"2|{TA}", "3|ஒரு ஸ்டார்ட்அப் பவுண்டர் കൂടിയാണ്"])
    # the AI answers the word in English with alternatives: not used; the word is written in Tamil letters instead
    replies["gemini-3.0-flash"] = [ok(answer), ok("കൂടിയാണ് = Is also / Together with")]
    out = TestClient(server.app).post("/api/task", json={"task": "translate_lines", "to": "Tamil", "text": src}).json()["text"]
    assert "Is also" not in out and L.leftover_words(out, src, "Tamil") == [] and "3|ஒரு ஸ்டார்ட்அப் பவுண்டர் கூடியாண" in out
    # alternatives in Tamil: the first one is used
    server._cooldown.clear()
    replies["gemini-3.0-flash"] = [ok(answer), ok("കൂടിയാണ് = கூட / மேலும்")]
    out = TestClient(server.app).post("/api/task", json={"task": "translate_lines", "to": "Tamil", "text": src}).json()["text"]
    assert out.endswith("3|ஒரு ஸ்டார்ட்அப் பவுண்டர் கூட")
