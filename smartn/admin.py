"""Django admin for the full SmartN card catalog."""

from django.contrib import admin, messages

from smartn.models import SmartNCard, SmartNCardItem, structural_problems


class SmartNCardItemInline(admin.StackedInline):
    model = SmartNCardItem
    extra = 0
    fields = ("slot", "label", "value", "is_correct", "aliases", "explanation")


@admin.register(SmartNCard)
class SmartNCardAdmin(admin.ModelAdmin):
    list_display = (
        "deck_id",
        "pack",
        "source",
        "type",
        "difficulty",
        "is_finnish_specific",
        "n",
        "status",
        "short_prompt",
        "stem",
        "updated_at",
    )
    list_filter = ("status", "difficulty", "is_finnish_specific", "pack", "source", "type")
    search_fields = ("deck_id", "stem", "prompt", "items__label", "items__value", "items__aliases")
    ordering = ("pack", "deck_id")
    list_per_page = 50
    inlines = [SmartNCardItemInline]
    readonly_fields = ("created_at", "updated_at")
    fieldsets = (
        (None, {"fields": ("deck_id", "pack", "source", "status", "type", "n", "prompt")}),
        ("Classification", {"fields": ("difficulty", "is_finnish_specific")}),
        (
            "Provenance & Notes",
            {"fields": ("stem", "notes"), "classes": ("collapse",)},
        ),
        ("Timestamps", {"fields": ("created_at", "updated_at")}),
    )
    actions = ("publish_cards", "unpublish_cards", "mark_finnish_specific", "unmark_finnish_specific")

    @admin.display(description="Prompt")
    def short_prompt(self, obj: SmartNCard) -> str:
        text = str(obj.prompt or "").strip()
        return text if len(text) <= 65 else text[:62] + "..."

    @admin.action(description="Validate selected cards and publish (live in game)")
    def publish_cards(self, request, queryset):
        """Flip cards to ``published`` only when they pass structural validation."""
        published: list[str] = []
        for card in queryset:
            problems = structural_problems(card)
            if problems:
                self.message_user(request, f"{card.deck_id} NOT published: " + "; ".join(problems), messages.ERROR)
            else:
                card.status = SmartNCard.Status.PUBLISHED
                card.save(update_fields=["status", "updated_at"])
                published.append(card.deck_id)
        if published:
            self.message_user(request, f"Published {len(published)} card(s): " + ", ".join(published), messages.SUCCESS)

    @admin.action(description="Move selected cards to draft (hide from game)")
    def unpublish_cards(self, request, queryset):
        count = queryset.update(status=SmartNCard.Status.DRAFT)
        self.message_user(request, f"Moved {count} card(s) to draft.", messages.SUCCESS)

    @admin.action(description="Flag selected cards as Finnish-specific (sets Very Hard)")
    def mark_finnish_specific(self, request, queryset):
        count = queryset.update(is_finnish_specific=True, difficulty=SmartNCard.Difficulty.VERY_HARD)
        self.message_user(request, f"Flagged {count} card(s) as Finnish-specific (very_hard).", messages.SUCCESS)

    @admin.action(description="Clear Finnish-specific flag on selected cards")
    def unmark_finnish_specific(self, request, queryset):
        count = queryset.update(is_finnish_specific=False)
        self.message_user(request, f"Cleared Finnish-specific flag on {count} card(s).", messages.SUCCESS)

    def save_related(self, request, obj, formsets, change):
        super().save_related(request, obj, formsets, change)
        # Inline edits may have broken a card that was marked published in the
        # same save (the card form validated against pre-inline items). Enforce
        # the "published => structurally playable" contract by reverting to draft.
        if obj.status == SmartNCard.Status.PUBLISHED:
            problems = structural_problems(obj)
            if problems:
                SmartNCard.objects.filter(pk=obj.pk).update(status=SmartNCard.Status.DRAFT)
                obj.status = SmartNCard.Status.DRAFT
                self.message_user(
                    request,
                    f"{obj.deck_id} reverted to draft: " + "; ".join(problems),
                    messages.ERROR,
                )
