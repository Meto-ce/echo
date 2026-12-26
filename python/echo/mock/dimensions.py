"""The dimensions mock reads a sentence on.

Twenty-four axes: how the sentence feels, what it wants, and what it is about.
A word pushes several of them at once, which is enough to tell "I am tired and
bored" from "I am tired but happy" without a model of any kind.
"""
from __future__ import annotations

DIMENSIONS = (
    # feeling
    "joy", "sadness", "anger", "fear", "calm", "excitement", "boredom",
    "gratitude", "loneliness", "affection", "curiosity", "tiredness",
    "focus", "stress",
    # wanting
    "help", "chat", "praise", "rest", "food", "music",
    # about
    "work", "study", "code", "control",
)

# A starting lexicon: Arabic (Egyptian) and English. It grows on its own as
# mock reads more, and every word here can be overridden from lexicon.json.
DEFAULT_LEXICON = {
    # tiredness / rest
    "تعبان": {"tiredness": 2.0, "rest": 1.5}, "مرهق": {"tiredness": 2.0, "rest": 1.0},
    "مش قادر": {"tiredness": 1.5, "rest": 1.0}, "نعسان": {"tiredness": 2.0, "rest": 1.5},
    "tired": {"tiredness": 2.0, "rest": 1.0}, "exhausted": {"tiredness": 2.0, "rest": 1.5},
    "نام": {"rest": 2.0}, "نوم": {"rest": 1.5, "tiredness": 1.0},
    "sleep": {"rest": 2.0}, "rest": {"rest": 1.5},
    # boredom / chat
    "زهقت": {"boredom": 2.0, "chat": 1.0}, "ملل": {"boredom": 2.0}, "ممل": {"boredom": 1.5},
    "bored": {"boredom": 2.0, "chat": 1.0}, "boring": {"boredom": 1.5},
    "اتكلم": {"chat": 2.0}, "كلمني": {"chat": 2.0}, "تحكي": {"chat": 1.5},
    "talk": {"chat": 2.0}, "chat": {"chat": 1.5},
    # affection / loneliness
    "بحبك": {"affection": 2.5, "joy": 1.0}, "حبيبي": {"affection": 2.0},
    "وحشتني": {"affection": 2.0, "loneliness": 1.5}, "love": {"affection": 2.0},
    "لوحدي": {"loneliness": 2.0, "sadness": 1.0}, "alone": {"loneliness": 2.0},
    # joy / sadness / anger / fear
    "مبسوط": {"joy": 2.0}, "فرحان": {"joy": 2.0}, "حلو": {"joy": 1.0},
    "happy": {"joy": 2.0}, "great": {"joy": 1.2}, "nice": {"joy": 0.8},
    "زعلان": {"sadness": 2.0}, "حزين": {"sadness": 2.0}, "مخنوق": {"sadness": 1.5, "stress": 1.0},
    "sad": {"sadness": 2.0}, "upset": {"sadness": 1.5},
    "غضبان": {"anger": 2.0}, "عصبي": {"anger": 1.5}, "قرف": {"anger": 1.2},
    "angry": {"anger": 2.0}, "annoying": {"anger": 1.2},
    "خايف": {"fear": 2.0}, "قلقان": {"fear": 1.5, "stress": 1.2},
    "afraid": {"fear": 2.0}, "worried": {"fear": 1.5, "stress": 1.0},
    # calm / stress / focus
    "هادي": {"calm": 2.0}, "رايق": {"calm": 1.5, "joy": 0.8},
    "calm": {"calm": 2.0}, "relax": {"calm": 1.5, "rest": 1.0},
    "مضغوط": {"stress": 2.0}, "متوتر": {"stress": 2.0}, "stress": {"stress": 2.0},
    "مركز": {"focus": 2.0}, "بذاكر": {"focus": 1.5, "study": 2.0},
    "focus": {"focus": 2.0},
    # gratitude / praise
    "شكرا": {"gratitude": 2.0, "joy": 0.5}, "متشكر": {"gratitude": 2.0},
    "تسلم": {"gratitude": 1.5}, "thanks": {"gratitude": 2.0}, "thank": {"gratitude": 2.0},
    "عاش": {"praise": 1.5, "joy": 1.0}, "جامد": {"praise": 1.5}, "برافو": {"praise": 2.0},
    "برو": {"praise": 1.2}, "nice work": {"praise": 2.0},
    # wanting
    "عايز": {"help": 1.0}, "عاوز": {"help": 1.0}, "محتاج": {"help": 1.5},
    "ساعدني": {"help": 2.0}, "help": {"help": 2.0}, "need": {"help": 1.0},
    "قولي": {"curiosity": 1.0, "chat": 0.8}, "ليه": {"curiosity": 1.5},
    "why": {"curiosity": 1.5}, "how": {"curiosity": 1.2},
    "جوعان": {"food": 2.0}, "أكل": {"food": 1.5}, "hungry": {"food": 2.0},
    "موسيقى": {"music": 2.0}, "اغنية": {"music": 2.0}, "music": {"music": 2.0},
    # work / study / code
    "شغل": {"work": 1.5}, "شغال": {"work": 1.5, "focus": 0.8},
    "work": {"work": 1.5}, "مشروع": {"work": 1.2, "code": 0.8},
    "امتحان": {"study": 2.0, "stress": 1.0}, "ذاكر": {"study": 2.0},
    "exam": {"study": 2.0}, "study": {"study": 1.5},
    "كود": {"code": 2.0}, "برمجة": {"code": 2.0}, "code": {"code": 2.0},
    "bug": {"code": 1.5, "stress": 0.8}, "ايرور": {"code": 1.2, "stress": 0.8},
    # control
    "صوت": {"control": 1.5, "music": 0.5}, "volume": {"control": 1.5},
    "اكتم": {"control": 2.0}, "mute": {"control": 2.0},
    "قفل": {"control": 1.5}, "lock": {"control": 1.5},
    "افتح": {"control": 1.5}, "open": {"control": 1.2},
    "سطوع": {"control": 1.5}, "brightness": {"control": 1.5},
}

# Words that say how the last answer landed.
POSITIVE = {"شكرا", "تسلم", "متشكر", "جامد", "عاش", "برافو", "حلو", "تمام", "ايوه",
            "thanks", "thank", "great", "nice", "perfect", "yes", "good"}
NEGATIVE = {"لأ", "لا", "غلط", "مش", "سيء", "وحش", "قرف", "زفت", "بايخ",
            "no", "wrong", "bad", "nope", "useless"}
