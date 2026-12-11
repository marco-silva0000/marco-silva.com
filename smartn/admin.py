"""Django admin for database-backed SmartN cards (broken-card fixing workflow)."""

from django.contrib import admin, messages

from smartn.models import SmartNCard, SmartNCardItem, structural_problems


class SmartNCardItemInline(admin.StackedInline):
    model = SmartNCardItem
    extra = 0
    fields = ("slot", "label", "value", "is_correct", "aliases", "explanation")


@admin.register(SmartNCard)
class SmartNCardAdmin(admin.ModelAdmin):
    list_display = ("deck_id", "pack", "stem", "type", "n", "status", "source_reason", "updated_at")
    list_filter = ("status", "pack", "type")
    search_fields = ("deck_id", "stem", "prompt")
    ordering = ("status", "pack", "deck_id")
    inlines = [SmartNCardItemInline]
    readonly_fields = ("created_at", "updated_at", "source_reason", "source_notes")
    fieldsets = (
        (None, {"fields": ("deck_id", "pack", "stem", "status", "type", "n", "prompt")}),
        (
            "Source (card_processor ingest)",
            {"fields": ("source_reason", "source_notes"), "classes": ("collapse",)},
        ),
        ("Timestamps", {"fields": ("created_at", "updated_at")}),
    )
    actions = ("mark_fixed",)

    @admin.action(description="Validate selected cards and mark them fixed (live in game)")
    def mark_fixed(self, request, queryset):
        """Flip cards to ``fixed`` only when they pass structural validation."""
        fixed: list[str] = []
        for card in queryset:
            problems = structural_problems(card)
            if problems:
                self.message_user(request, f"{card.deck_id} NOT fixed: " + "; ".join(problems), messages.ERROR)
            else:
                card.status = SmartNCard.Status.FIXED
                card.save(update_fields=["status", "updated_at"])
                fixed.append(card.deck_id)
        if fixed:
            self.message_user(request, "Marked fixed: " + ", ".join(fixed), messages.SUCCESS)

    def save_related(self, request, obj, formsets, change):
        super().save_related(request, obj, formsets, change)
        # Inline edits may have broken a card that was marked fixed in the same
        # save (the card form validated against pre-inline items). Enforce the
        # "fixed => structurally playable" contract by reverting with a message.
        if obj.status == SmartNCard.Status.FIXED:
            problems = structural_problems(obj)
            if problems:
                SmartNCard.objects.filter(pk=obj.pk).update(status=SmartNCard.Status.BROKEN)
                obj.status = SmartNCard.Status.BROKEN
                self.message_user(
                    request,
                    f"{obj.deck_id} reverted to broken: " + "; ".join(problems),
                    messages.ERROR,
                )
