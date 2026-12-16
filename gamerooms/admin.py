from django.contrib import admin
from django.utils.html import format_html

from .models import GamePrompt, QuestionFeedback, QuestionUsage, Room


@admin.register(GamePrompt)
class GamePromptAdmin(admin.ModelAdmin):
    list_display = (
        "prompt_id",
        "text_preview",
        "game_type",
        "domain",
        "difficulty",
        "status_badge",
        "bracket_badge",
        "source",
        "times_used",
        "last_used_at",
        "submitter_name",
        "is_active",
    )
    list_filter = (
        "status",
        "game_type",
        "domain",
        "difficulty",
        "cardinality_bracket",
        "source",
        "is_active",
        "created_at",
    )
    search_fields = (
        "prompt_id",
        "source_smartn_id",
        "text",
        "submitter_name",
        "submitter_room",
        "reviewer_notes",
    )
    ordering = ("-created_at",)
    readonly_fields = ("times_used", "last_used_at", "created_at", "updated_at")

    fieldsets = (
        (
            "Prompt Content",
            {
                "fields": (
                    "prompt_id",
                    "source_smartn_id",
                    "text",
                    "domain",
                    "game_type",
                    "is_active",
                )
            },
        ),
        (
            "Cardinality & Validation",
            {
                "fields": (
                    "difficulty",
                    "cardinality_bracket",
                    "estimated_cardinality",
                    "sample_answers",
                    "obscurity_examples",
                    "invalid_answers",
                ),
                "description": "Difficulty and cardinality bracket determine when this prompt appears in Goldilocks pacing mode.",
            },
        ),
        (
            "Multilingual Translations",
            {
                "fields": ("translations",),
                "classes": ("collapse",),
                "description": "Dictionary of localized prompt texts, e.g. {'pt': '...', 'es': '...', 'it': '...'}",
            },
        ),
        (
            "Curation & Moderation",
            {
                "fields": (
                    "status",
                    "source",
                    "submitter_name",
                    "submitter_room",
                    "reviewer_notes",
                ),
                "description": "Moderate user-submitted questions here before approving them into the active rotation.",
            },
        ),
        (
            "Usage Telemetry & Variety",
            {
                "fields": ("times_used", "last_used_at", "created_at", "updated_at"),
                "classes": ("collapse",),
            },
        ),
    )

    actions = [
        "approve_prompts",
        "reject_prompts",
        "mark_pending",
        "reset_usage_statistics",
    ]

    @admin.display(description="Prompt Text")
    def text_preview(self, obj):
        return obj.text[:65] + ("..." if len(obj.text) > 65 else "")

    @admin.display(description="Status")
    def status_badge(self, obj):
        colors = {
            GamePrompt.STATUS_APPROVED: ("#16a34a", "#ffffff", "Approved"),
            GamePrompt.STATUS_PENDING: ("#d97706", "#ffffff", "Pending Review"),
            GamePrompt.STATUS_REJECTED: ("#dc2626", "#ffffff", "Rejected"),
            GamePrompt.STATUS_ARCHIVED: ("#64748b", "#ffffff", "Archived"),
        }
        bg, fg, label = colors.get(obj.status, ("#475569", "#ffffff", obj.status))
        return format_html(
            '<span style="background:{}; color:{}; padding:3px 8px; border-radius:4px; font-weight:600; font-size:11px;">{}</span>',
            bg,
            fg,
            label,
        )

    @admin.display(description="Bracket")
    def bracket_badge(self, obj):
        colors = {
            GamePrompt.CARDINALITY_BROAD: "#2563eb",
            GamePrompt.CARDINALITY_MEDIUM: "#0891b2",
            GamePrompt.CARDINALITY_TIGHT: "#7c3aed",
            GamePrompt.CARDINALITY_NARROW: "#c026d3",
        }
        bg = colors.get(obj.cardinality_bracket, "#475569")
        return format_html(
            '<span style="background:{}; color:#fff; padding:2px 6px; border-radius:3px; font-size:10px;">{}</span>',
            bg,
            obj.cardinality_bracket.upper(),
        )

    @admin.action(description="✅ Approve selected prompts into active rotation")
    def approve_prompts(self, request, queryset):
        updated = queryset.update(status=GamePrompt.STATUS_APPROVED, is_active=True)
        self.message_user(request, f"{updated} prompt(s) successfully approved into active rotation.")

    @admin.action(description="❌ Reject selected prompts")
    def reject_prompts(self, request, queryset):
        updated = queryset.update(status=GamePrompt.STATUS_REJECTED, is_active=False)
        self.message_user(request, f"{updated} prompt(s) rejected.")

    @admin.action(description="⏳ Mark selected prompts as Pending Review")
    def mark_pending(self, request, queryset):
        updated = queryset.update(status=GamePrompt.STATUS_PENDING)
        self.message_user(request, f"{updated} prompt(s) marked as pending review.")

    @admin.action(description="🔄 Reset question usage counts to 0")
    def reset_usage_statistics(self, request, queryset):
        updated = queryset.update(times_used=0, last_used_at=None)
        self.message_user(request, f"Usage telemetry reset for {updated} prompt(s).")


@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "title",
        "game_type",
        "status_badge",
        "language",
        "creator",
        "max_players",
        "created_at",
    )
    list_filter = ("game_type", "status", "language", "is_active")
    search_fields = ("code", "title", "creator")
    ordering = ("-created_at",)

    @admin.display(description="Status")
    def status_badge(self, obj):
        colors = {
            Room.STATUS_OPEN: ("#16a34a", "Open"),
            Room.STATUS_RUNNING: ("#2563eb", "Running"),
            Room.STATUS_FINISHED: ("#64748b", "Finished"),
        }
        bg, label = colors.get(obj.status, ("#475569", obj.status))
        return format_html(
            '<span style="background:{}; color:#fff; padding:2px 6px; border-radius:4px; font-weight:600; font-size:11px;">{}</span>',
            bg,
            label,
        )


@admin.register(QuestionUsage)
class QuestionUsageAdmin(admin.ModelAdmin):
    list_display = (
        "game_type",
        "question_id",
        "times_used",
        "heat",
        "effective_heat_display",
        "last_used_at",
    )
    list_filter = ("game_type",)
    search_fields = ("question_id",)
    ordering = ("-heat", "-times_used")
    readonly_fields = ("game_type", "question_id", "times_used", "heat", "last_used_at")
    actions = ["reset_heat"]

    @admin.display(description="Effective Heat (Decayed)")
    def effective_heat_display(self, obj):
        from .question_heat import effective_heat

        return f"{effective_heat(obj.heat, obj.last_used_at):.2f}"

    @admin.action(description="❄️ Cool down / reset heat")
    def reset_heat(self, request, queryset):
        updated = queryset.update(times_used=0, heat=0.0, last_used_at=None)
        self.message_user(request, f"Heat reset to 0 for {updated} question record(s).")


@admin.register(QuestionFeedback)
class QuestionFeedbackAdmin(admin.ModelAdmin):
    list_display = (
        "status_badge",
        "game_type",
        "reason",
        "question_id",
        "snapshot_preview",
        "comment_preview",
        "language",
        "created_at",
    )
    list_filter = ("status", "game_type", "reason", "language", "created_at")
    search_fields = ("question_id", "question_snapshot", "comment", "admin_notes")
    ordering = ("-created_at",)
    readonly_fields = (
        "game_type",
        "question_id",
        "question_snapshot",
        "reason",
        "comment",
        "language",
        "created_at",
        "updated_at",
    )
    actions = ["mark_reviewed", "mark_resolved", "mark_dismissed"]

    @admin.display(description="Question")
    def snapshot_preview(self, obj):
        snap = obj.question_snapshot or ""
        return snap[:60] + ("..." if len(snap) > 60 else "")

    @admin.display(description="Comment")
    def comment_preview(self, obj):
        c = obj.comment or ""
        return c[:70] + ("..." if len(c) > 70 else "")

    @admin.display(description="Status")
    def status_badge(self, obj):
        colors = {
            QuestionFeedback.STATUS_OPEN: ("#d97706", "Open"),
            QuestionFeedback.STATUS_REVIEWED: ("#2563eb", "Reviewed"),
            QuestionFeedback.STATUS_RESOLVED: ("#16a34a", "Resolved"),
            QuestionFeedback.STATUS_DISMISSED: ("#64748b", "Dismissed"),
        }
        bg, label = colors.get(obj.status, ("#475569", obj.status))
        return format_html(
            '<span style="background:{}; color:#fff; padding:2px 6px; border-radius:4px; font-weight:600; font-size:11px;">{}</span>',
            bg,
            label,
        )

    @admin.action(description="👀 Mark selected feedback as Reviewed")
    def mark_reviewed(self, request, queryset):
        updated = queryset.update(status=QuestionFeedback.STATUS_REVIEWED)
        self.message_user(request, f"{updated} feedback item(s) marked as Reviewed.")

    @admin.action(description="✅ Mark selected feedback as Resolved")
    def mark_resolved(self, request, queryset):
        updated = queryset.update(status=QuestionFeedback.STATUS_RESOLVED)
        self.message_user(request, f"{updated} feedback item(s) marked as Resolved.")

    @admin.action(description="🚫 Dismiss selected feedback")
    def mark_dismissed(self, request, queryset):
        updated = queryset.update(status=QuestionFeedback.STATUS_DISMISSED)
        self.message_user(request, f"{updated} feedback item(s) dismissed.")
