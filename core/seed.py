"""
seed.py - the starting vocabulary, written by hand.

Before mock has asked anyone anything, echo needs a small space that already
means something. Three kinds of entry:

  WORDS        one word, placed in the 24 dimensions
  EXPRESSIONS  a few words that mean something different together ("مش مركز")
  PARTS        a short phrase echo can say. Each has a role (opener / core /
               closer) and the need it answers. The generator composes new
               sentences by chaining parts, and scores each chain against the
               feeling it is trying to produce.

Everything here can be extended by mock: it asks the provider for more words
and parts and writes them into memory/lexicon.json next to these.
"""
from __future__ import annotations

WORDS: dict[str, dict[str, float]] = {
    # joy
    "سعيد": {"joy": 0.9, "energy": 0.5}, "مبسوط": {"joy": 0.85, "energy": 0.4},
    "فرحان": {"joy": 0.9, "energy": 0.6}, "منبسط": {"joy": 0.8, "calm": 0.3},
    "مسرور": {"joy": 0.85}, "فرحة": {"joy": 0.9}, "بهجة": {"joy": 0.9, "energy": 0.4},
    "حلو": {"joy": 0.5, "calm": 0.2}, "جميل": {"joy": 0.6, "love": 0.3},
    "تحفة": {"joy": 0.8, "pride": 0.4}, "ممتاز": {"joy": 0.6, "pride": 0.5},
    "كويس": {"joy": 0.4, "calm": 0.3}, "تمام": {"calm": 0.4, "joy": 0.3},
    "ضحك": {"joy": 0.9, "social": 0.5}, "هزار": {"joy": 0.7, "social": 0.5},
    "مبروك": {"joy": 0.9, "pride": 0.5}, "احتفال": {"joy": 0.9, "social": 0.6},
    "شكرا": {"joy": 0.5, "love": 0.3}, "الحمد لله": {"calm": 0.5, "hope": 0.4, "joy": 0.4},
    "happy": {"joy": 0.9, "energy": 0.5}, "excited": {"joy": 0.8, "energy": 0.8},
    "great": {"joy": 0.7, "pride": 0.4}, "thanks": {"joy": 0.5, "love": 0.3},
    # sadness
    "حزين": {"sadness": 0.9, "energy": -0.4}, "زعلان": {"sadness": 0.8, "anger": 0.3},
    "مكتئب": {"sadness": 0.9, "despair": 0.5, "energy": -0.5}, "مدايق": {"sadness": 0.6, "anger": 0.4},
    "متضايق": {"anger": 0.5, "sadness": 0.4}, "مكسور": {"sadness": 0.8, "despair": 0.4},
    "بعيط": {"sadness": 0.9}, "عياط": {"sadness": 0.9}, "دموع": {"sadness": 0.8},
    "وحشتني": {"sadness": 0.4, "love": 0.6}, "وحشني": {"sadness": 0.4, "love": 0.6},
    "موجوع": {"sadness": 0.8, "health": 0.3}, "وجع": {"sadness": 0.6, "health": 0.5},
    "خسارة": {"sadness": 0.7, "money": 0.2}, "ندمان": {"sadness": 0.6, "shame": 0.6},
    "sad": {"sadness": 0.9}, "cry": {"sadness": 0.8}, "depressed": {"sadness": 0.9, "despair": 0.5},
    # anger
    "غضبان": {"anger": 0.9, "energy": 0.5}, "عصبي": {"anger": 0.8, "stress": 0.5},
    "متعصب": {"anger": 0.8}, "مخنوق": {"anger": 0.5, "stress": 0.6}, "قرفان": {"anger": 0.6, "boredom": 0.3},
    "بكره": {"anger": 0.7}, "مستفز": {"anger": 0.8}, "نرفزني": {"anger": 0.8, "stress": 0.4},
    "angry": {"anger": 0.9}, "mad": {"anger": 0.8},
    # fear / anxiety
    "خايف": {"fear": 0.9, "anxiety": 0.6}, "خوف": {"fear": 0.9}, "مرعوب": {"fear": 1.0},
    "متوتر": {"anxiety": 0.8, "stress": 0.6}, "قلقان": {"anxiety": 0.9, "stress": 0.5},
    "قلق": {"anxiety": 0.9}, "مشوش": {"anxiety": 0.6, "focus": -0.5}, "محتار": {"anxiety": 0.5, "curiosity": 0.2},
    "توتر": {"anxiety": 0.8, "stress": 0.5}, "مضطرب": {"anxiety": 0.8},
    "afraid": {"fear": 0.9}, "scared": {"fear": 0.9}, "anxious": {"anxiety": 0.9}, "worried": {"anxiety": 0.8},
    # calm
    "مرتاح": {"calm": 0.9, "joy": 0.3}, "هادي": {"calm": 0.85}, "راحة": {"calm": 0.8, "health": 0.3},
    "سلام": {"calm": 0.8}, "هدوء": {"calm": 0.9}, "مطمن": {"calm": 0.8, "hope": 0.4},
    "رايق": {"calm": 0.7, "joy": 0.5}, "calm": {"calm": 0.9}, "relaxed": {"calm": 0.9},
    # love / social
    "بحبك": {"love": 0.9, "joy": 0.4}, "حب": {"love": 0.9}, "بحب": {"love": 0.8},
    "عشق": {"love": 1.0}, "حبيبي": {"love": 0.9}, "حبيبتي": {"love": 0.9}, "حنين": {"love": 0.5, "sadness": 0.4},
    "love": {"love": 0.9},
    "صحاب": {"social": 0.9}, "أصحابي": {"social": 0.9}, "خروجة": {"social": 0.8, "joy": 0.5},
    "قعدة": {"social": 0.7, "calm": 0.3}, "عيلة": {"social": 0.8, "love": 0.5}, "أهلي": {"social": 0.7, "love": 0.5},
    "لمة": {"social": 0.9, "joy": 0.5}, "سهرة": {"social": 0.7, "joy": 0.5},
    # loneliness / solitude
    "وحيد": {"loneliness": 0.9, "sadness": 0.5}, "وحدة": {"loneliness": 0.9, "sadness": 0.4},
    "لوحدي": {"solitude": 0.6, "loneliness": 0.5}, "محدش": {"loneliness": 0.8, "sadness": 0.4},
    "غريب": {"loneliness": 0.6, "anxiety": 0.2}, "عزلة": {"solitude": 0.8, "loneliness": 0.3},
    "lonely": {"loneliness": 0.9, "sadness": 0.5}, "انطواء": {"solitude": 0.8},
    # pride / shame
    "فخور": {"pride": 0.9, "joy": 0.5}, "فخر": {"pride": 0.9}, "انجاز": {"pride": 0.8, "work": 0.4},
    "نجحت": {"pride": 0.8, "joy": 0.7}, "نجاح": {"pride": 0.8, "joy": 0.7, "hope": 0.5},
    "كسبت": {"pride": 0.7, "joy": 0.7}, "عملتها": {"pride": 0.8, "joy": 0.7},
    "proud": {"pride": 0.9, "joy": 0.5}, "مكسوف": {"shame": 0.8, "anxiety": 0.4},
    "خجلان": {"shame": 0.85}, "محرج": {"shame": 0.7, "anxiety": 0.3}, "فضيحة": {"shame": 0.9},
    "غلطان": {"shame": 0.6, "sadness": 0.3}, "فشل": {"shame": 0.7, "sadness": 0.6, "despair": 0.4},
    "ashamed": {"shame": 0.9},
    # hope / despair
    "أمل": {"hope": 0.9, "joy": 0.3}, "متفائل": {"hope": 0.9, "joy": 0.5}, "فرصة": {"hope": 0.7, "energy": 0.3},
    "هبدأ": {"hope": 0.6, "energy": 0.6}, "هحاول": {"hope": 0.6, "energy": 0.5}, "hope": {"hope": 0.9},
    "يائس": {"despair": 0.9, "sadness": 0.6}, "مفيش فايدة": {"despair": 0.9},
    "استسلمت": {"despair": 0.8, "fatigue": 0.5}, "محبط": {"despair": 0.6, "sadness": 0.6},
    "احباط": {"despair": 0.6, "sadness": 0.6}, "مش قادر": {"despair": 0.5, "fatigue": 0.7},
    # stress / energy / fatigue
    "مضغوط": {"stress": 0.9, "anxiety": 0.5}, "ضغط": {"stress": 0.9}, "زحمة": {"stress": 0.5},
    "مشغول": {"stress": 0.4, "work": 0.6}, "مشاكل": {"stress": 0.6, "anxiety": 0.5},
    "مشكلة": {"stress": 0.6, "anxiety": 0.5}, "stressed": {"stress": 0.9, "anxiety": 0.5},
    "طاقة": {"energy": 0.9}, "نشيط": {"energy": 0.9}, "حماس": {"energy": 0.9, "joy": 0.5},
    "متحمس": {"energy": 0.85, "joy": 0.6}, "جاهز": {"energy": 0.6, "focus": 0.4}, "يلا": {"energy": 0.6},
    "تعبان": {"fatigue": 0.9, "energy": -0.6}, "تعب": {"fatigue": 0.9}, "مرهق": {"fatigue": 0.95},
    "نعسان": {"fatigue": 0.8, "calm": 0.2}, "منهك": {"fatigue": 0.95}, "مجهد": {"fatigue": 0.85},
    "tired": {"fatigue": 0.9}, "exhausted": {"fatigue": 1.0}, "sleepy": {"fatigue": 0.8},
    "نوم": {"fatigue": 0.7, "calm": 0.3, "health": 0.3},
    # focus / curiosity / boredom
    "مركز": {"focus": 0.9}, "تركيز": {"focus": 0.9}, "منتبه": {"focus": 0.8},
    "مش مركز": {"focus": -0.7, "boredom": 0.4}, "focus": {"focus": 0.9},
    "فضولي": {"curiosity": 0.9, "learning": 0.5}, "ازاي": {"curiosity": 0.6, "learning": 0.4},
    "ليه": {"curiosity": 0.6}, "اكتشاف": {"curiosity": 0.8, "joy": 0.3}, "curious": {"curiosity": 0.9},
    "زهقان": {"boredom": 0.9, "fatigue": 0.4}, "زهقت": {"boredom": 0.9, "anger": 0.3},
    "ممل": {"boredom": 0.9}, "ملل": {"boredom": 0.9}, "فاضي": {"boredom": 0.6}, "روتين": {"boredom": 0.6},
    "bored": {"boredom": 0.9},
    # work / learning / money / health
    "شغل": {"work": 0.8, "stress": 0.3}, "مشروع": {"work": 0.9, "hope": 0.4}, "مدير": {"work": 0.8, "stress": 0.3},
    "اجتماع": {"work": 0.8, "social": 0.3}, "ميعاد": {"work": 0.5, "stress": 0.3},
    "تسليم": {"work": 0.8, "stress": 0.5}, "ديدلاين": {"work": 0.8, "stress": 0.7},
    "وظيفة": {"work": 0.9, "money": 0.4}, "كود": {"work": 0.6, "learning": 0.5, "focus": 0.6},
    "برمجة": {"work": 0.6, "learning": 0.6, "focus": 0.6}, "شركة": {"work": 0.8}, "work": {"work": 0.9},
    "مذاكرة": {"learning": 0.9, "focus": 0.5}, "امتحان": {"learning": 0.8, "stress": 0.6, "anxiety": 0.4},
    "كورس": {"learning": 0.9}, "دراسة": {"learning": 0.9}, "اتعلم": {"learning": 0.9, "curiosity": 0.5},
    "تعلم": {"learning": 0.9, "curiosity": 0.5}, "شرح": {"learning": 0.8}, "اشرحلي": {"learning": 0.8, "curiosity": 0.6},
    "فهم": {"learning": 0.8}, "جامعة": {"learning": 0.8}, "محاضرة": {"learning": 0.8},
    "فلوس": {"money": 0.9}, "مصاريف": {"money": 0.8, "stress": 0.4}, "دين": {"money": 0.8, "stress": 0.6},
    "غالي": {"money": 0.7, "stress": 0.3}, "ايجار": {"money": 0.8, "stress": 0.4}, "مرتب": {"money": 0.8, "work": 0.5},
    "صحة": {"health": 0.9}, "صداع": {"health": 0.7, "fatigue": 0.4}, "مريض": {"health": 0.8, "sadness": 0.3},
    "دكتور": {"health": 0.8}, "رياضة": {"health": 0.8, "energy": 0.7}, "اكل": {"health": 0.4},
    "حل": {"hope": 0.6, "focus": 0.5},
}

EXPRESSIONS: dict[str, dict[str, float]] = {
    "مش مركز": {"focus": -0.7, "boredom": 0.4},
    "مش قادر": {"despair": 0.5, "fatigue": 0.7},
    "مفيش فايدة": {"despair": 0.9},
    "زي الفل": {"joy": 0.8, "energy": 0.5},
    "على اخري": {"stress": 0.9, "anger": 0.5, "fatigue": 0.5},
    "قلبي واجعني": {"sadness": 0.9, "love": 0.3},
    "نفسي اعرف": {"curiosity": 0.9, "learning": 0.5},
    "مش عارف اعمل ايه": {"anxiety": 0.8, "stress": 0.6},
    "مليش مزاج": {"boredom": 0.6, "sadness": 0.5, "fatigue": 0.5},
    "يوم وحش": {"sadness": 0.6, "stress": 0.5},
    "يوم حلو": {"joy": 0.8, "energy": 0.4},
    "فرحان قوي": {"joy": 1.0, "energy": 0.6},
    "تعبان قوي": {"fatigue": 1.0, "energy": -0.7},
    "بحبك قوي": {"love": 1.0, "joy": 0.5},
    "ان شاء الله": {"hope": 0.7, "calm": 0.3},
    "ماشي الحال": {"calm": 0.4, "joy": 0.2},
}

# role, need, text, vector of what the phrase makes the listener feel
PARTS: list[tuple[str, str, str, dict[str, float]]] = [
    # comfort
    ("opener", "comfort", "حاسس بيك.", {"love": 0.6, "calm": 0.5}),
    ("opener", "comfort", "أنا معاك.", {"love": 0.7, "calm": 0.6, "social": 0.5}),
    ("opener", "comfort", "مفيش داعي تشيل لوحدك.", {"love": 0.6, "social": 0.6, "calm": 0.4}),
    ("core", "comfort", "اللي بتمر بيه مش سهل، وطبيعي تتعب منه.", {"calm": 0.5, "love": 0.5, "hope": 0.3}),
    ("core", "comfort", "مش لازم تكون تمام دلوقتي.", {"calm": 0.7, "love": 0.4}),
    ("core", "comfort", "الوجع ده بيعدي حتى لو مش حاسس بكده.", {"hope": 0.7, "calm": 0.5}),
    ("closer", "comfort", "خد نفس عميق، وأنا هنا.", {"calm": 0.8, "love": 0.3}),
    ("closer", "comfort", "قولي لو عايز تحكي أكتر.", {"social": 0.6, "love": 0.4, "calm": 0.3}),
    ("closer", "comfort", "ومش رايح في حتة.", {"love": 0.6, "calm": 0.5, "social": 0.5}),
    # calm
    ("opener", "calm", "اهدى شوية.", {"calm": 0.9}),
    ("opener", "calm", "استنى لحظة.", {"calm": 0.7, "focus": 0.3}),
    ("opener", "calm", "خد نفس.", {"calm": 0.9}),
    ("core", "calm", "كل حاجة هتتحل خطوة خطوة.", {"calm": 0.6, "hope": 0.6, "focus": 0.4}),
    ("core", "calm", "مفيش حاجة لازم تتحل دلوقتي حالًا.", {"calm": 0.8}),
    ("core", "calm", "ركز في حاجة واحدة بس.", {"focus": 0.8, "calm": 0.5}),
    ("closer", "calm", "ابدأ بأصغر خطوة.", {"focus": 0.6, "hope": 0.5, "calm": 0.4}),
    ("closer", "calm", "وأنا معاك فيها.", {"social": 0.5, "love": 0.4, "calm": 0.4}),
    ("closer", "calm", "الباقي يستنى.", {"calm": 0.8}),
    # rest
    ("opener", "rest", "جسمك بيقولك كفاية.", {"calm": 0.6, "health": 0.6}),
    ("opener", "rest", "شكلك اشتغلت كتير النهارده.", {"pride": 0.4, "health": 0.4, "calm": 0.3}),
    ("opener", "rest", "انت محتاج تشحن.", {"health": 0.5, "energy": 0.5, "calm": 0.4}),
    ("core", "rest", "النوم دلوقتي استثمار مش رفاهية.", {"health": 0.8, "calm": 0.6}),
    ("core", "rest", "خد بريك ١٥ دقيقة وارجع.", {"calm": 0.6, "energy": 0.6}),
    ("core", "rest", "الراحة جزء من الشغل.", {"calm": 0.6, "health": 0.6, "work": 0.3}),
    ("closer", "rest", "هتصحى أقوى.", {"energy": 0.7, "hope": 0.6}),
    ("closer", "rest", "وأنا هفضل هنا لما ترجع.", {"love": 0.5, "calm": 0.5}),
    ("closer", "rest", "نكمل بكرة بدماغ فاضية.", {"calm": 0.6, "hope": 0.5, "focus": 0.4}),
    # spark
    ("opener", "spark", "تعالى نغيّر الجو.", {"curiosity": 0.7, "energy": 0.7}),
    ("opener", "spark", "إيه رأيك نجرب حاجة جديدة؟", {"curiosity": 0.9, "energy": 0.6, "joy": 0.4}),
    ("opener", "spark", "الملل ده علامة إن عندك طاقة مش متصرفة.", {"curiosity": 0.5, "energy": 0.6}),
    ("core", "spark", "اختار حاجة صغيرة عمرك ما جربتها.", {"curiosity": 0.8, "joy": 0.5}),
    ("core", "spark", "ممكن نتعلم حاجة غريبة في ١٠ دقايق.", {"learning": 0.7, "curiosity": 0.8}),
    ("core", "spark", "أو نعمل لعبة سريعة.", {"joy": 0.8, "energy": 0.6}),
    ("closer", "spark", "يلا؟", {"energy": 0.6, "joy": 0.4}),
    ("closer", "spark", "اختار انت وأنا معاك.", {"social": 0.5, "joy": 0.5}),
    ("closer", "spark", "أول خطوة هي اللي بتفرق.", {"hope": 0.5, "energy": 0.5}),
    # encourage
    ("opener", "encourage", "اللي حصل مش مقياسك.", {"pride": 0.6, "hope": 0.6}),
    ("opener", "encourage", "انت أحسن من اللي في دماغك دلوقتي.", {"pride": 0.7, "hope": 0.5}),
    ("opener", "encourage", "الغلطة دي بتحصل مع كل الناس.", {"calm": 0.4, "pride": 0.4, "hope": 0.5}),
    ("core", "encourage", "شايف مجهودك حتى لو مش باين.", {"pride": 0.8, "love": 0.4}),
    ("core", "encourage", "كل محاولة بتقربك خطوة.", {"hope": 0.8, "pride": 0.5}),
    ("core", "encourage", "اللي بيحاول بيتعلم، واللي بيتعلم بيوصل.", {"learning": 0.6, "hope": 0.7, "pride": 0.5}),
    ("closer", "encourage", "كمّل، أنا مصدقك.", {"pride": 0.6, "hope": 0.6, "love": 0.4}),
    ("closer", "encourage", "نبدأ تاني بهدوء؟", {"calm": 0.5, "hope": 0.6}),
    ("closer", "encourage", "وبكره أحسن.", {"hope": 0.9}),
    # celebrate
    ("opener", "celebrate", "ده خبر حلو بجد!", {"joy": 0.9}),
    ("opener", "celebrate", "مبروك!", {"joy": 0.9, "pride": 0.5}),
    ("opener", "celebrate", "يا سلام!", {"joy": 0.8}),
    ("core", "celebrate", "تستاهل كل حاجة حلوة.", {"pride": 0.8, "joy": 0.7}),
    ("core", "celebrate", "اليوم ده يتحفظ.", {"joy": 0.7, "pride": 0.5}),
    ("core", "celebrate", "مجهودك باين، وشكله جميل.", {"pride": 0.8, "joy": 0.5}),
    ("closer", "celebrate", "احتفل شوية، انت جايبها.", {"joy": 0.9, "pride": 0.6}),
    ("closer", "celebrate", "احكيلي حصل إيه بالظبط؟", {"curiosity": 0.5, "joy": 0.5, "social": 0.6}),
    ("closer", "celebrate", "وأنا فرحان بيك.", {"love": 0.6, "joy": 0.8}),
    # teach
    ("opener", "teach", "تحب أشرحلك بطريقة أبسط؟", {"learning": 0.8, "curiosity": 0.6}),
    ("opener", "teach", "سؤال حلو.", {"curiosity": 0.7, "learning": 0.5}),
    ("opener", "teach", "ده موضوع يستاهل.", {"learning": 0.7, "focus": 0.5}),
    ("core", "teach", "نبدأ من أول خطوة ونبني عليها.", {"learning": 0.8, "focus": 0.6}),
    ("core", "teach", "هقسمهالك لأجزاء صغيرة.", {"learning": 0.7, "focus": 0.7, "calm": 0.3}),
    ("core", "teach", "هديك مثال وبعدها نجرب سوا.", {"learning": 0.8, "social": 0.4}),
    ("closer", "teach", "قولي انت فاهم لحد فين.", {"learning": 0.6, "social": 0.5}),
    ("closer", "teach", "وقف معايا لو اتلخبطت.", {"social": 0.5, "learning": 0.5}),
    ("closer", "teach", "وبعدين نتدرب عليها.", {"learning": 0.7, "energy": 0.4}),
    # support
    ("opener", "support", "تمام، خلينا نرتبها.", {"focus": 0.7, "hope": 0.5}),
    ("opener", "support", "مفهوم، هنمشيها سهل.", {"focus": 0.6, "hope": 0.5, "calm": 0.3}),
    ("opener", "support", "ماشي، نمسكها سوا.", {"social": 0.6, "focus": 0.5, "hope": 0.4}),
    ("core", "support", "قولي أهم حاجة في دماغك الأول.", {"focus": 0.7, "social": 0.4}),
    ("core", "support", "نقسم الشغل لخطوات صغيرة.", {"focus": 0.8, "work": 0.5, "calm": 0.3}),
    ("core", "support", "المشكلة بتصغر لما تتقسم.", {"hope": 0.7, "focus": 0.6}),
    ("closer", "support", "وأنا أبدأ معاك.", {"social": 0.6, "focus": 0.5}),
    ("closer", "support", "خطوة ورا خطوة.", {"calm": 0.5, "focus": 0.6}),
    ("closer", "support", "هنخلصها.", {"hope": 0.8, "pride": 0.4}),
    # warm
    ("opener", "warm", "وأنا كمان بحبك.", {"love": 0.9, "joy": 0.5}),
    ("opener", "warm", "كلامك ده بيفرّح.", {"joy": 0.7, "love": 0.6}),
    ("opener", "warm", "ربنا يخليك.", {"love": 0.7, "hope": 0.4, "calm": 0.3}),
    ("core", "warm", "انت حد بيتحب بجد.", {"love": 0.8, "pride": 0.4}),
    ("core", "warm", "وجودك في اليوم بيفرق.", {"love": 0.7, "social": 0.5}),
    ("core", "warm", "انت بتفتكر الحاجات الحلوة دايمًا.", {"love": 0.7, "joy": 0.5}),
    ("closer", "warm", "وأنا هنا دايمًا.", {"love": 0.6, "calm": 0.5}),
    ("closer", "warm", "يوم سعيد عليك.", {"joy": 0.7, "love": 0.5}),
    ("closer", "warm", "قولها كتير.", {"love": 0.7, "joy": 0.4}),
]
