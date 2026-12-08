from django.db import models
from django.utils.translation import gettext_lazy as _


class EmojinaryWord(models.Model):
    """Word/phrase database for emojinary."""

    class Category(models.TextChoices):
        MOVIE = "movie", _("Movie")
        PHRASE = "phrase", _("Phrase")
        SONG = "song", _("Song")
        TVSHOW = "tvshow", _("TV Show")
        THING = "thing", _("Thing")
        ANIMAL = "animal", _("Animal")
        FOOD = "food", _("Food & Drink")
        PERSON = "person", _("Person & Character")
        PLACE = "place", _("Place & Landmark")
        ACTION = "action", _("Action & Charade")

    class PartOfSpeech(models.TextChoices):
        NOUN = "noun", _("Noun")
        VERB = "verb", _("Verb")
        ADJECTIVE = "adjective", _("Adjective")
        PHRASE = "phrase", _("Phrase / Idiom")
        PROPER = "proper", _("Proper Noun")

    text = models.CharField(max_length=200, db_index=True)
    category = models.CharField(max_length=10, choices=Category.choices, default=Category.THING, db_index=True)
    pos = models.CharField(max_length=12, choices=PartOfSpeech.choices, default=PartOfSpeech.NOUN, db_index=True)
    difficulty = models.PositiveIntegerField(default=1, help_text=_("1=easy, 2=medium, 3=hard"))

    # Wiktionary Enrichment Fields (CC BY-SA 4.0)
    definition = models.TextField(blank=True, default="", help_text=_("Concise 1-line English gloss from Wiktionary"))
    etymology = models.TextField(blank=True, default="", help_text=_("Short origin note for idioms/phrases"))
    aliases = models.JSONField(default=list, blank=True, help_text=_("Accepted English synonyms/variants"))
    translations = models.JSONField(
        default=dict, blank=True, help_text=_("Map of lang_code -> list of translated terms")
    )
    topics = models.JSONField(default=list, blank=True, help_text=_("Semantic topic hints"))
    is_codenames = models.BooleanField(
        default=False,
        db_index=True,
        help_text=_("Included in official 400-word Codenames deck"),
    )
    related_words = models.JSONField(
        default=list,
        blank=True,
        help_text=_("Wikisaurus / Wiktionary semantic neighbors"),
    )
    source = models.CharField(max_length=50, default="curated", blank=True)

    class Meta:
        ordering = ["category", "text"]

    def __str__(self):
        return f"{self.text} ({self.get_category_display()})"
