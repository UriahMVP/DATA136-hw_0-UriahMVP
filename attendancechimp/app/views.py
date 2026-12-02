"""
views.py — HTTP request handlers for AttendanceChimp.

Each view corresponds to one URL endpoint.  Views receive an HTTP request,
interact with the database via models.py, and return an HTTP response.
"""

import io
import json
import uuid
import random
import string
from datetime import datetime
from zoneinfo import ZoneInfo

from django.contrib.auth import authenticate, login
from django.contrib.auth.models import User
from django.db import transaction
from django.http import (
    HttpResponse,
    HttpResponseBadRequest,
    HttpResponseForbidden,
    JsonResponse,
)
from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from .models import (
    StudentProfile,
    InstructorProfile,
    Course,
    Lecture,
    QRCodeUpload,
    getUploadsForCourse,
    decodeQR
)

# from .models import (InstructorProfile, StudentProfile, Course, Enrollment,
#                      Lecture, QRCodeUpload, is_instructor, is_student,
#                      getUploadsForCourse)

CDT = ZoneInfo("America/Chicago")

# ---------------------------------------------------------------------------
# HW2  — index, time, sum
# ---------------------------------------------------------------------------

def index(request):
    """Render the home page (index.html)."""
    context = {
        "current_time": datetime.now(CDT).strftime("%H:%M"),
        "logged_in_user": request.user
    }
    return render(request, 'app/index.html', context)

def time_view(request):
    """Return the current Central time in HH:MM format."""
    current_time = datetime.now(CDT)
    return HttpResponse(current_time.strftime("%H:%M"))

def sum_view(request):
    """Return the sum of two numbers as an HTML paragraph."""
    n1 = float(request.GET.get("n1", 0))
    n2 = float(request.GET.get("n2", 0))

    return HttpResponse(f"<p>{n1 + n2}</p>", content_type="text/html")

# ---------------------------------------------------------------------------
# HW4  — user creation
# ---------------------------------------------------------------------------

@require_GET
def new(request):
    """Display the user registration form."""
    return render(request, "app/new.html")

@csrf_exempt
@require_POST
@transaction.atomic
def createUser(request):
    """Create a new student or instructor account."""

    username = request.POST.get("user_name", "").strip()
    email = request.POST.get("email", "").strip()
    password = request.POST.get("password", "")
    is_student = request.POST.get("is_student")

    if not username or not email or not password:
        return HttpResponseBadRequest("Missing required fields.")

    if is_student not in ("0", "1"):
        return HttpResponseBadRequest("Invalid role.")

    if User.objects.filter(email__iexact=email).exists():
        return HttpResponseBadRequest("Email already registered.")

    if User.objects.filter(username=username).exists():
        return HttpResponseBadRequest("Username already taken.")

    user = User.objects.create_user(
        username=username,
        email=email,
        password=password
    )

    if is_student == "1":
        StudentProfile.objects.create(user=user)
    else:
        InstructorProfile.objects.create(user=user)

    login(request, user)

    return HttpResponse("User created successfully.", status=200)

# ---------------------------------------------------------------------------
# HW5  — courses, lectures, QR uploads, dump
# ---------------------------------------------------------------------------

def new_course(request):
    if not request.user.is_authenticated:
        return HttpResponse(status=401)
    return render(request, "app/new_course.html")

def new_lecture(request):
    if not request.user.is_authenticated:
        return HttpResponse(status=401)
    courses = Course.objects.all()
    return render(request, "app/new_lecture.html", {"courses": courses})

def new_qr_upload(request):
    if not request.user.is_authenticated:
        return HttpResponse(status=401)
    return render(request, "app/new_qr_upload.html")

@csrf_exempt
def createCourse(request):
    if not request.user.is_authenticated:
        return HttpResponse(status=401)

    instructor = InstructorProfile.objects.filter(user=request.user).first()
    if instructor is None:
        return HttpResponse(status=401)

    if request.method != "POST":
        return HttpResponse(status=405)

    name = request.POST.get("course-name")
    course_number = request.POST.get("course-number") or name
    start = request.POST.get("start-time")
    end = request.POST.get("end-time")

    if not all([name, course_number, start, end]):
        return HttpResponse(status=400)

    days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

    selected_days = {
        day: bool(request.POST.get("day-" + day))
        for day in days
    }

    schedule = (
        f"{','.join(day for day in days if selected_days[day])} "
        f"{start}-{end}"
    )

    Course.objects.create(
        name=name,
        course=course_number,
        instructor=instructor,
        meeting_sched=schedule,
        start_time=start,
        end_time=end,
        **selected_days
    )

    return HttpResponse(status=200)


@csrf_exempt
def createLecture(request):
    if not request.user.is_authenticated:
        return HttpResponse(status=401)

    instructor = InstructorProfile.objects.filter(user=request.user).first()
    if instructor is None:
        return HttpResponse(status=401)

    if request.method != "POST":
        return HttpResponse(status=405)

    name = request.POST.get("choice")
    course = Course.objects.filter(name=name).first()

    if course is None:
        return HttpResponse(status=400)

    qrdata = request.POST.get("qrdata")

    if qrdata is None:
        qrdata = ''.join(random.choices(
            string.ascii_letters + string.digits, k=16
        ))

    Lecture.objects.create(
        course=course,
        date=timezone.localdate(),
        qr_identifier=qrdata
    )

    return HttpResponse(status=200)

@csrf_exempt
def createQRCodeUpload(request):
    if not request.user.is_authenticated:
        return HttpResponse(status=401)

    student = StudentProfile.objects.filter(user=request.user).first()
    if student is None:
        return HttpResponse(status=401)

    if request.method != "POST":
        return HttpResponse(status=405)

    image = request.FILES.get("imageUpload")

    if image is None:
        return HttpResponse(status=400)

    qrdata = decodeQR(image)

    lecture = None

    if qrdata is not None:
        lecture = Lecture.objects.filter(
            qr_identifier=qrdata
        ).first()

    QRCodeUpload.objects.create(
        student=student,
        image=image,
        lecture=lecture
    )

    if lecture is None:
        return JsonResponse({"error": "Invalid QR code"}, status=400)

    return JsonResponse({"status": "ok"}, status=200)

def dumpUploads(request):
    if not request.user.is_authenticated:
        return HttpResponse(status=401)

    instructor = InstructorProfile.objects.filter(user=request.user).first()
    if instructor is None:
        return HttpResponse(status=401)

    if request.method != "GET":
        return HttpResponse(status=405)

    data = []

    for upload in QRCodeUpload.objects.all():
        data.append({
            "username": upload.student.user.username,
            "upload_time": (
                timezone.localtime(upload.uploaded_at)
                .strftime("%Y-%m-%d %H:%M:%S") 
            )
        })

    return JsonResponse(data, safe=False)

# ---------------------------------------------------------------------------
# HW6  — getUploads
# ---------------------------------------------------------------------------

def getUploads(request):
    if (
        not request.user.is_authenticated
        or not InstructorProfile.objects.filter(user=request.user).exists()
    ):
        return JsonResponse({"error": "Unauthorized"}, status=401)

    course = request.GET.get("course")

    if not course:
        return JsonResponse(
            {"error": "Missing course parameter"},
            status=400
        )

    uploads = getUploadsForCourse(course)

    results = [
        {
            "username": upload.student.user.username,
            "upload_time": timezone.localtime(
                upload.uploaded_at,
                ZoneInfo("America/Chicago")
            ).strftime("%Y-%m-%d %H:%M:%S")
        }
        for upload in uploads
    ]

    return JsonResponse(results, safe=False)

