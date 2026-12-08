import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from gamerooms.security import sanitize_header_filename, sanitize_ics_field

TZ = ZoneInfo("Europe/Helsinki")


def ics_maker(request):
    return render(request, "tools/ics_maker.html")


@require_POST
def ics_extract(request):
    """AI extraction — returns parsed event details as JSON."""
    text = request.POST.get("text", "").strip()
    url = request.POST.get("url", "").strip()

    if not text and not url:
        return JsonResponse({"error": _("Provide text or a URL.")}, status=400)

    source = text or f"Content from {url}"
    if text and url:
        source = f"URL: {url}\n\n{text}"

    from tools.ai_extract import extract_event

    event = extract_event(source)
    return JsonResponse(event)


@require_POST
def ics_download(request):
    """Generate and return an .ics file from the extracted event data."""
    try:
        data = json.loads(request.body)
        if not isinstance(data, dict):
            return JsonResponse({"error": _("Invalid JSON object.")}, status=400)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"error": _("Invalid JSON payload.")}, status=400)

    title = sanitize_ics_field(data.get("title", "Event"), default="Event")
    dtstart = _parse_dt(data.get("start")) or datetime.now(TZ)
    dtend = _parse_dt(data.get("end")) or dtstart + timedelta(hours=1)
    location = sanitize_ics_field(data.get("location", ""))
    description = sanitize_ics_field(data.get("description", ""))
    safe_filename = sanitize_header_filename(title, default="Event")

    ics = (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:-//marco-silva.com//ics-maker//EN\r\n"
        "BEGIN:VEVENT\r\n"
        f"DTSTART:{dtstart.strftime('%Y%m%dT%H%M%S')}\r\n"
        f"DTEND:{dtend.strftime('%Y%m%dT%H%M%S')}\r\n"
        f"SUMMARY:{title}\r\n"
    )
    if location:
        ics += f"LOCATION:{location}\r\n"
    if description:
        ics += f"DESCRIPTION:{description}\r\n"
    ics += "END:VEVENT\r\nEND:VCALENDAR\r\n"

    response = HttpResponse(ics, content_type="text/calendar")
    response["Content-Disposition"] = f'attachment; filename="{safe_filename}.ics"'
    return response


def _parse_dt(value):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=TZ)
        return dt
    except (ValueError, TypeError):
        return None
