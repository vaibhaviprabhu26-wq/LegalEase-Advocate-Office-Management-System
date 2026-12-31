from flask import (
    Blueprint,
    request,
    render_template,
    redirect,
    url_for,
    session,
    send_from_directory
)

import os

from bson.objectid import ObjectId

from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)

from werkzeug.utils import secure_filename

from datetime import datetime, timedelta

from database.db import (
    users,
    appointments,
    cases,
    hearings,
    documents,
    notifications,
    contacts,
    availability_settings,
    blocked_dates
)


# =========================================================
# AUTH BLUEPRINT
# =========================================================

auth = Blueprint(
    "auth",
    __name__
)


def _auth_no_cache(response):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


def _time_to_minutes(value):
    try:
        text = str(value or "").strip().upper()
        if not text:
            return None
        if "AM" in text or "PM" in text:
            parsed = datetime.strptime(text, "%I:%M %p")
            return parsed.hour * 60 + parsed.minute
        hour, minute = map(int, text.split(":"))
        return hour * 60 + minute
    except Exception:
        return None


def _normalize_appointment_time(value):
    text = str(value or "").strip().upper()
    if not text:
        return ""
    try:
        if "AM" in text or "PM" in text:
            return datetime.strptime(text, "%I:%M %p").strftime("%H:%M")
        return datetime.strptime(text, "%H:%M").strftime("%H:%M")
    except ValueError:
        return text


def _get_client_availability(date_string):

    try:
        selected_date = datetime.strptime(
            date_string,
            "%Y-%m-%d"
        )

    except (ValueError, TypeError):
        return {
            "available": False,
            "slots": [],
            "message": "Invalid date."
        }

    settings = availability_settings.find_one(
        {"_id": "admin_availability"}
    ) or {}

    weekly = settings.get(
        "weekly_schedule",
        []
    )

    slot_duration = int(
        settings.get(
            "slot_duration",
            30
        ) or 30
    )

    buffer_time = int(
        settings.get(
            "buffer_time",
            0
        ) or 0
    )

    advance_booking = int(
        settings.get(
            "advance_booking",
            30
        ) or 30
    )

    # -----------------------------------------------------
    # BOOKING DATE RANGE
    # -----------------------------------------------------

    today = datetime.utcnow().date()

    selected = selected_date.date()

    first_bookable_date = (
        today + timedelta(days=1)
    )

    last_bookable_date = (
        today + timedelta(
            days=advance_booking
        )
    )

    if selected < first_bookable_date:

        return {
            "available": False,
            "slots": [],
            "message":
                "Appointments can be booked from tomorrow."
        }

    if selected > last_bookable_date:

        return {
            "available": False,
            "slots": [],
            "message":
                f"Appointments can be booked only up to "
                f"{advance_booking} days in advance."
        }

    # -----------------------------------------------------
    # WEEKDAY
    # -----------------------------------------------------

    weekday = selected_date.strftime("%A")

    day_config = next(
        (
            item
            for item in weekly
            if item.get("day") == weekday
        ),
        None
    )

    if not day_config:

        return {
            "available": False,
            "slots": [],
            "message":
                "No availability configured for this day."
        }

    # -----------------------------------------------------
    # CLOSED DAY
    # -----------------------------------------------------

    if not bool(
        day_config.get(
            "available",
            False
        )
    ):

        return {
            "available": False,
            "slots": [],
            "message":
                f"{weekday} is not available for appointments."
        }

    # -----------------------------------------------------
    # BLOCKED DATE
    # -----------------------------------------------------

    blocked = blocked_dates.find_one({
        "date": date_string
    })

    if blocked:

        reason = str(
            blocked.get(
                "reason",
                ""
            )
        ).strip()

        if reason:

            message = (
                f"This date is blocked: {reason}."
            )

        else:

            message = (
                "This date is blocked by the administrator."
            )

        return {
            "available": False,
            "slots": [],
            "message": message
        }

    # -----------------------------------------------------
    # WORKING HOURS
    # -----------------------------------------------------

    start = _time_to_minutes(
        day_config.get(
            "start_time"
        )
    )

    end = _time_to_minutes(
        day_config.get(
            "end_time"
        )
    )

    if (
        start is None
        or end is None
        or end <= start
    ):

        return {
            "available": False,
            "slots": [],
            "message":
                "No valid working hours are configured."
        }

    # -----------------------------------------------------
    # BOOKED SLOTS
    # -----------------------------------------------------

    booked_cursor = appointments.find(
        {
            "appointment_date":
                date_string,

            "status": {
                "$nin": [
                    "Rejected",
                    "Cancelled",
                    "Completed"
                ]
            }
        },
        {
            "appointment_time": 1
        }
    )

    booked_times = set()

    for item in booked_cursor:

        raw_time = item.get(
            "appointment_time"
        )

        if raw_time:

            normalized = (
                _normalize_appointment_time(
                    raw_time
                )
            )

            if normalized:

                booked_times.add(
                    normalized
                )

    # -----------------------------------------------------
    # GENERATE AVAILABLE SLOTS
    # -----------------------------------------------------

    slots = []

    cursor = start

    step = max(
        slot_duration + buffer_time,
        slot_duration
    )

    while cursor + slot_duration <= end:

        value = (
            f"{cursor // 60:02d}:"
            f"{cursor % 60:02d}"
        )

        if value not in booked_times:

            slots.append(
                value
            )

        cursor += step

    if not slots:

        return {
            "available": False,
            "slots": [],
            "message":
                "All appointment slots are booked."
        }

    return {
        "available": True,
        "slots": slots,
        "message": ""
    }


@auth.after_request
def auth_no_cache(response):
    if request.endpoint and request.endpoint.startswith("auth."):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


# =========================================================
# REGISTER
# =========================================================

@auth.route(
    "/register",
    methods=["GET", "POST"]
)
def register():

    # =====================================================
    # GET
    # =====================================================

    if request.method == "GET":

        return render_template(
            "register.html"
        )


    # =====================================================
    # POST - FORM DATA
    # =====================================================

    full_name = request.form.get(
        "full_name",
        ""
    ).strip()

    email = request.form.get(
        "email",
        ""
    ).strip().lower()

    mobile = request.form.get(
        "mobile",
        ""
    ).strip()

    dob = request.form.get(
        "dob",
        ""
    ).strip()

    gender = request.form.get(
        "gender",
        ""
    ).strip()

    address = request.form.get(
        "address",
        ""
    ).strip()

    city = request.form.get(
        "city",
        ""
    ).strip()

    state = request.form.get(
        "state",
        ""
    ).strip()

    password = request.form.get(
        "password",
        ""
    )

    confirm_password = request.form.get(
        "confirm_password",
        ""
    )


    # =====================================================
    # REQUIRED FIELDS
    # =====================================================

    if not all([
        full_name,
        email,
        mobile,
        dob,
        password,
        confirm_password
    ]):

        return render_template(
            "register.html",
            message="Please fill all required fields.",
            category="error"
        )


    # =====================================================
    # MOBILE VALIDATION
    # =====================================================

    if not mobile.isdigit() or len(mobile) != 10:

        return render_template(
            "register.html",
            message="Please enter a valid 10-digit mobile number.",
            category="error"
        )


    # =====================================================
    # EMAIL EXISTING CHECK
    # =====================================================

    existing_user = users.find_one({
        "email": email
    })


    if existing_user:

        return render_template(
            "register.html",
            message="Email already registered.",
            category="error"
        )


    # =====================================================
    # PASSWORD MATCH
    # =====================================================

    if password != confirm_password:

        return render_template(
            "register.html",
            message="Password does not match.",
            category="error"
        )


    # =====================================================
    # PASSWORD LENGTH
    # =====================================================

    if len(password) < 6:

        return render_template(
            "register.html",
            message="Password must be at least 6 characters.",
            category="error"
        )


    # =====================================================
    # DOB VALIDATION
    # Minimum age = 12
    # Maximum age = 120
    # =====================================================

    try:

        dob_date = datetime.strptime(
            dob,
            "%Y-%m-%d"
        )

        today = datetime.utcnow()

        age = (
            today.year -
            dob_date.year -
            (
                (
                    today.month,
                    today.day
                )
                <
                (
                    dob_date.month,
                    dob_date.day
                )
            )
        )


        if dob_date > today:

            return render_template(
                "register.html",
                message="Date of birth cannot be in the future.",
                category="error"
            )


        if age < 12:

            return render_template(
                "register.html",
                message="You must be at least 12 years old.",
                category="error"
            )


        if age > 120:

            return render_template(
                "register.html",
                message="Please enter a valid date of birth.",
                category="error"
            )


    except ValueError:

        return render_template(
            "register.html",
            message="Please enter a valid date of birth.",
            category="error"
        )


    # =====================================================
    # HASH PASSWORD
    # =====================================================

    hashed_password = generate_password_hash(
        password
    )


    # =====================================================
    # CURRENT TIME
    # =====================================================

    now = datetime.utcnow()


    # =====================================================
    # CREATE USER
    # =====================================================

    user_data = {

        # -------------------------------------------------
        # BASIC INFORMATION
        # -------------------------------------------------

        "full_name":
            full_name,

        "email":
            email,

        "mobile":
            mobile,


        # -------------------------------------------------
        # PERSONAL INFORMATION
        # -------------------------------------------------

        "dob":
            dob,

        "gender":
            gender,


        # -------------------------------------------------
        # ADDRESS INFORMATION
        # -------------------------------------------------

        "address":
            address,

        "city":
            city,

        "state":
            state,


        # -------------------------------------------------
        # OTHER PROFILE FIELDS
        # -------------------------------------------------

        "alternate_phone":
            "",

        "status":
            "Active",


        # -------------------------------------------------
        # PASSWORD
        # -------------------------------------------------

        "password":
            hashed_password,


        # -------------------------------------------------
        # TIMESTAMPS
        # -------------------------------------------------

        "created_at":
            now,

        "updated_at":
            now

    }


    # =====================================================
    # SAVE TO MONGODB
    # =====================================================

    try:

        result = users.insert_one(
            user_data
        )

        print(
            "USER REGISTERED:",
            result.inserted_id
        )

    except Exception as e:

        print(
            "REGISTRATION ERROR:",
            e
        )

        return render_template(
            "register.html",
            message="Registration failed. Please try again.",
            category="error"
        )


    # =====================================================
    # SUCCESS
    # =====================================================

    return redirect(
        url_for(
            "auth.login"
        )
    )



# =========================================================
# LOGIN
# =========================================================

@auth.route(
    "/login",
    methods=["GET", "POST"]
)
def login():

    if request.method == "POST":

        email = request.form.get(
            "email",
            ""
        ).strip()

        password = request.form.get(
            "password",
            ""
        )


        # -------------------------------------------------
        # FIND USER
        # -------------------------------------------------

        user = users.find_one({
            "email":
                email
        })


        if not user:

            return render_template(
                "login.html",
                message="Email not registered.",
                category="error"
            )


        # -------------------------------------------------
        # PASSWORD
        # -------------------------------------------------

        if not check_password_hash(
            user.get("password", ""),
            password
        ):

            return render_template(
                "login.html",
                message="Incorrect password.",
                category="error"
            )


        # -------------------------------------------------
        # SESSION
        # -------------------------------------------------

        session.permanent = True

        session["user_id"] = str(
            user["_id"]
        )

        session["user_email"] = (
            user.get("email", "")
        )

        session["user_name"] = (
            user.get("full_name")
            or user.get("name")
            or "Client"
        )


        # -------------------------------------------------
        # PREVIOUS PAGE
        # -------------------------------------------------

        next_page = session.pop(
            "next_page",
            None
        )


        if next_page == "contact":

            return redirect(
                url_for("contact")
            )


        # -------------------------------------------------
        # NORMAL LOGIN
        # -------------------------------------------------

        return redirect(
            url_for("home")
        )


    return render_template(
        "login.html"
    )


# =========================================================
# APPOINTMENT PAGE
# =========================================================

@auth.route("/appointment")
def appointment():

    if "user_id" not in session:
        return redirect(url_for("auth.login"))

    try:
        user_object_id = ObjectId(session["user_id"])
    except Exception:
        session.clear()
        return redirect(url_for("auth.login"))

    user = users.find_one({
        "_id": user_object_id
    })

    if not user:
        session.clear()
        return redirect(url_for("auth.login"))

    settings = availability_settings.find_one({
        "_id": "admin_availability"
    }) or {
        "slot_duration": 30,
        "advance_booking": 30,
        "buffer_time": 0
    }

    return render_template(
        "appointment.html",
        user=user,
        slot_duration=settings.get("slot_duration", 30),
        advance_booking=settings.get("advance_booking", 30),
        buffer_time=settings.get("buffer_time", 0)
    )


# =========================================================
# CLIENT AVAILABILITY API
# =========================================================

@auth.route("/api/availability", methods=["GET"])
@auth.route("/api/availability/slots", methods=["GET"])
def client_availability_api():
    if "user_id" not in session:
        return {"success": False, "message": "Login required.", "slots": []}, 401
    date_string = request.args.get("date", "").strip()
    result = _get_client_availability(date_string)
    return {"success": True, "date": date_string, "available": result["available"], "slots": result["slots"], "message": result["message"]}


@auth.route("/api/appointment/booked-slots", methods=["GET"])
def booked_slots_api():
    if "user_id" not in session:
        return {"success": False, "message": "Login required.", "slots": []}, 401
    date_string = request.args.get("date", "").strip()
    booked = appointments.find({
        "appointment_date": date_string,
        "status": {"$nin": ["Rejected", "Cancelled", "Completed"]}
    }, {"appointment_time": 1})
    return {"success": True, "date": date_string, "slots": sorted({str(item.get("appointment_time", "")) for item in booked if item.get("appointment_time")})}


# =========================================================
# BOOK APPOINTMENT
# =========================================================

@auth.route(
    "/book-appointment",
    methods=["POST"]
)
def book_appointment():

    # -----------------------------------------------------
    # LOGIN CHECK
    # -----------------------------------------------------

    if "user_id" not in session:

        return redirect(
            url_for("auth.login")
        )


    # -----------------------------------------------------
    # FORM DATA
    # -----------------------------------------------------

    full_name = request.form.get(
        "full_name",
        ""
    ).strip()

    email = request.form.get(
        "email",
        ""
    ).strip()

    mobile = request.form.get(
        "mobile",
        ""
    ).strip()

    appointment_date = request.form.get(
        "appointment_date",
        ""
    ).strip()

    appointment_time = request.form.get(
        "appointment_time",
        ""
    ).strip()

    case_type = request.form.get(
        "case_type",
        ""
    ).strip()

    address = request.form.get(
        "address",
        ""
    ).strip()

    case_description = request.form.get(
        "case_description",
        ""
    ).strip()


    # -----------------------------------------------------
    # VALIDATION
    # -----------------------------------------------------

    if not all([

        full_name,
        email,
        mobile,
        appointment_date,
        appointment_time,
        case_type,
        address,
        case_description

    ]):

        return render_template(
            "appointment.html",
            message="Please fill all fields.",
            category="error"
        )


    # -----------------------------------------------------
    # GET USER
    # -----------------------------------------------------

    try:

        user_object_id = ObjectId(
            session["user_id"]
        )

    except Exception:

        session.clear()

        return redirect(
            url_for("auth.login")
        )


    user = users.find_one({
        "_id":
            user_object_id
    })


    if not user:

        session.clear()

        return redirect(
            url_for("auth.login")
        )


    # -----------------------------------------------------
    # AVAILABILITY + DUPLICATE SLOT VALIDATION
    # -----------------------------------------------------
    try:
        datetime.strptime(appointment_date, "%Y-%m-%d")
    except ValueError:
        return render_template("appointment.html", message="Please select a valid appointment date.", category="error")

    appointment_time = _normalize_appointment_time(appointment_time)

    if not appointment_time or _time_to_minutes(appointment_time) is None:
        return render_template(
            "appointment.html",
            message="Please select a valid appointment time.",
            category="error"
        )

    availability = _get_client_availability(appointment_date)
    existing_slot = appointments.find_one({
        "appointment_date": appointment_date,
        "appointment_time": appointment_time,
        "status": {"$nin": ["Rejected", "Cancelled", "Completed"]}
    })

    if existing_slot:
        return render_template("appointment.html", message="This date and time is already booked. Please choose another slot.", category="error")

    if appointment_time not in availability.get("slots", []):
        return render_template("appointment.html", message=availability.get("message") or "The selected date/time is not available.", category="error")

    # -----------------------------------------------------
    # GENERATE APPOINTMENT NUMBER
    # -----------------------------------------------------

    last_appointment = appointments.find_one(
        {
            "appointment_number": {
                "$exists": True
            }
        },
        sort=[
            ("appointment_number", -1)
        ]
    )


    if last_appointment:

        next_number = (
            last_appointment.get(
                "appointment_number",
                0
            ) + 1
        )

    else:

        next_number = 1


    appointment_id = (
        f"APT{next_number:03d}"
    )


    # -----------------------------------------------------
    # APPOINTMENT DATA
    # -----------------------------------------------------

    appointment_data = {

        "appointment_id":
            appointment_id,

        "appointment_number":
            next_number,

        "user_id":
            user_object_id,

        "full_name":
            full_name,

        "email":
            email,

        "mobile":
            mobile,

        "appointment_date":
            appointment_date,

        "appointment_time":
            appointment_time,

        "case_type":
            case_type,

        "address":
            address,

        "case_description":
            case_description,

        "status":
            "Pending",

        "created_at":
            datetime.utcnow(),

        "updated_at":
            datetime.utcnow()

    }


    result = appointments.insert_one(
        appointment_data
    )


    # -----------------------------------------------------
    # NOTIFICATION
    # -----------------------------------------------------

    notifications.insert_one({

        "user_id":
            user_object_id,

        "appointment_id":
            result.inserted_id,

        "title":
            "Appointment Submitted",

        "message":
            (
                f"Appointment request submitted "
                f"for {appointment_date} at "
                f"{appointment_time}."
            ),

        "type":
            "appointment",

        "status":
            "unread",

        "created_at":
            datetime.utcnow()

    })

    # ADMIN BELL NOTIFICATION
    notifications.insert_one({
        "user_id": "admin",
        "recipient_user_id": user_object_id,
        "client_name": full_name,
        "appointment_id": result.inserted_id,
        "title": "New Appointment Request",
        "message": f"{full_name} requested an appointment for {appointment_date} at {appointment_time}.",
        "type": "Appointment",
        "related_to": f"{appointment_date} {appointment_time}",
        "status": "unread",
        "sender": "system",
        "created_at": datetime.utcnow(),
        "updated_at": datetime.utcnow()
    })


    return redirect(
        url_for(
            "auth.profile"
        )
    )


# =========================================================
# CLIENT PROFILE / DASHBOARD
# =========================================================

@auth.route(
    "/profile"
)
def profile():

    # -----------------------------------------------------
    # LOGIN CHECK
    # -----------------------------------------------------

    if "user_id" not in session:

        return redirect(
            url_for("auth.login")
        )


    # -----------------------------------------------------
    # USER OBJECT ID
    # -----------------------------------------------------

    try:

        user_object_id = ObjectId(
            session["user_id"]
        )

    except Exception:

        session.clear()

        return redirect(
            url_for("auth.login")
        )


    # -----------------------------------------------------
    # USER
    # -----------------------------------------------------

    user = users.find_one({

        "_id":
            user_object_id

    })


    if not user:

        session.clear()

        return redirect(
            url_for("auth.login")
        )


    # =====================================================
    # CASES
    # =====================================================

    cases_data = list(

        cases.find({

            "$or": [

                {
                    "user_id":
                        user_object_id
                },

                {
                    "user_id":
                        str(user_object_id)
                },

                {
                    "client_id":
                        user_object_id
                },

                {
                    "client_id":
                        str(user_object_id)
                }

            ]

        })
        .sort(
            "created_at",
            -1
        )

    )


    # =====================================================
    # APPOINTMENTS
    # =====================================================

    appointments_data = list(

        appointments.find({

            "$or": [

                {
                    "user_id":
                        user_object_id
                },

                {
                    "user_id":
                        str(user_object_id)
                }

            ]

        })
        .sort(
            "created_at",
            -1
        )

    )


    # =====================================================
    # DOCUMENTS
    # =====================================================

    documents_data = list(

        documents.find({

            "$or": [

                {
                    "user_id":
                        user_object_id
                },

                {
                    "user_id":
                        str(user_object_id)
                },

                {
                    "client_id":
                        user_object_id
                },

                {
                    "client_id":
                        str(user_object_id)
                }

            ]

        })
        .sort(
            "uploaded_at",
            -1
        )

    )


    # =====================================================
    # NOTIFICATIONS
    # =====================================================

    notifications_data = list(

        notifications.find({

            "$or": [

                {"user_id": user_object_id},
                {"user_id": str(user_object_id)},
                {"recipient_user_id": user_object_id},
                {"recipient_user_id": str(user_object_id)}

            ]

        })
        .sort(
            "created_at",
            -1
        )

    )


    # =====================================================
    # SELECTED CASE
    # =====================================================

    selected_case = {}

    if cases_data:

        selected_case = cases_data[0]


    # =====================================================
    # RENDER
    # =====================================================

    return render_template(

        "dashboardclient.html",

        user=user,

        cases=cases_data,

        selected_case=selected_case,

        documents=documents_data,

        appointments=appointments_data,

        notifications=notifications_data

    )


# =========================================================
# CLIENT DOCUMENT UPLOAD
# ONE DOCUMENT BELONGS TO ONE CASE
# =========================================================

@auth.route(
    "/upload-document/<case_id>",
    methods=["GET", "POST"]
)
def upload_document(case_id):

    # -----------------------------------------------------
    # LOGIN
    # -----------------------------------------------------

    if "user_id" not in session:

        return redirect(
            url_for("auth.login")
        )


    # -----------------------------------------------------
    # CLIENT ID
    # -----------------------------------------------------

    try:

        user_object_id = ObjectId(
            session["user_id"]
        )

    except Exception:

        session.clear()

        return redirect(
            url_for("auth.login")
        )


    # -----------------------------------------------------
    # CASE ID
    # -----------------------------------------------------

    try:

        case_object_id = ObjectId(
            case_id
        )

    except Exception:

        return redirect(
            url_for("auth.profile")
        )


    # -----------------------------------------------------
    # CHECK CASE BELONGS TO CLIENT
    # -----------------------------------------------------

    case = cases.find_one({

        "_id":
            case_object_id,

        "$or": [

            {
                "user_id":
                    user_object_id
            },

            {
                "user_id":
                    str(user_object_id)
            },

            {
                "client_id":
                    user_object_id
            },

            {
                "client_id":
                    str(user_object_id)
            }

        ]

    })


    if not case:

        return redirect(
            url_for("auth.profile")
        )


    # =====================================================
    # GET
    # =====================================================

    if request.method == "GET":

        return redirect(
            url_for(
                "auth.profile"
            )
        )


    # =====================================================
    # POST
    # =====================================================

    file = request.files.get(
        "document"
    )


    # -----------------------------------------------------
    # FILE CHECK
    # -----------------------------------------------------

    if not file:

        return redirect(
            url_for("auth.profile")
        )


    if not file.filename:

        return redirect(
            url_for("auth.profile")
        )


    # -----------------------------------------------------
    # ALLOWED FILES
    # -----------------------------------------------------

    allowed_extensions = {

        "pdf",
        "doc",
        "docx",
        "jpg",
        "jpeg",
        "png"

    }


    original_filename = (
        file.filename
    )


    if "." not in original_filename:

        return redirect(
            url_for("auth.profile")
        )


    extension = (

        original_filename
        .rsplit(
            ".",
            1
        )[-1]
        .lower()

    )


    if extension not in allowed_extensions:

        return redirect(
            url_for("auth.profile")
        )


    # -----------------------------------------------------
    # SAFE NAME
    # -----------------------------------------------------

    safe_filename = secure_filename(
        original_filename
    )


    if not safe_filename:

        return redirect(
            url_for("auth.profile")
        )


    # -----------------------------------------------------
    # MAX SIZE CHECK = 10 MB
    # -----------------------------------------------------

    file.seek(
        0,
        os.SEEK_END
    )

    file_size = file.tell()

    file.seek(
        0
    )


    max_size = (
        10 * 1024 * 1024
    )


    if file_size > max_size:

        return redirect(
            url_for("auth.profile")
        )


    # -----------------------------------------------------
    # UNIQUE FILE NAME
    # -----------------------------------------------------

    timestamp = datetime.utcnow().strftime(
        "%Y%m%d%H%M%S%f"
    )


    stored_filename = (

        f"{timestamp}_"
        f"{safe_filename}"

    )


    # -----------------------------------------------------
    # UPLOAD FOLDER
    # -----------------------------------------------------

    upload_folder = os.path.join(

        os.getcwd(),

        "uploads"

    )


    os.makedirs(

        upload_folder,

        exist_ok=True

    )


    # -----------------------------------------------------
    # FILE PATH
    # -----------------------------------------------------

    file_path = os.path.join(

        upload_folder,

        stored_filename

    )


    # -----------------------------------------------------
    # SAVE FILE
    # -----------------------------------------------------

    file.save(
        file_path
    )


    # -----------------------------------------------------
    # ACTUAL SAVED FILE SIZE
    # -----------------------------------------------------

    try:

        actual_file_size = os.path.getsize(
            file_path
        )

    except OSError:

        actual_file_size = file_size


    # -----------------------------------------------------
    # CLIENT DETAILS
    # -----------------------------------------------------

    user = users.find_one({

        "_id":
            user_object_id

    })


    client_name = (

        user.get("full_name")

        or

        user.get("name")

        or

        user.get("email")

        or

        "Unknown Client"

    )


    # -----------------------------------------------------
    # CASE DETAILS
    # -----------------------------------------------------

    case_code = case.get(
        "case_id",
        ""
    )


    case_number = case.get(
        "case_number",
        ""
    )


    case_title = case.get(
        "case_title",
        ""
    )


    # -----------------------------------------------------
    # FILE TYPE
    # -----------------------------------------------------

    if extension == "pdf":

        file_type = "PDF"

    elif extension in [
        "doc",
        "docx"
    ]:

        file_type = "Word"

    elif extension in [
        "jpg",
        "jpeg",
        "png"
    ]:

        file_type = "Image"

    else:

        file_type = "Other"


    # =====================================================
    # SAVE DOCUMENT IN MONGODB
    # =====================================================

    result = documents.insert_one({

        "user_id":
            user_object_id,

        "client_id":
            user_object_id,

        "client_name":
            client_name,

        "case_id":
            case_object_id,

        "case_code":
            case_code,

        "case_number":
            case_number,

        "case_title":
            case_title,

        "file_name":
            safe_filename,

        "stored_filename":
            stored_filename,

        "file_path":
            file_path,

        "extension":
            extension,

        "file_type":
            file_type,

        "size":
            actual_file_size,

        "uploaded_by":
            "Client",

        "uploaded_at":
            datetime.utcnow()

    })


    # =====================================================
    # ADMIN NOTIFICATION
    # =====================================================

    notifications.insert_one({

        "user_id":
            "admin",

        "case_id":
            case_object_id,

        "document_id":
            result.inserted_id,

        "title":
            "New Document Uploaded",

        "message":
            (
                f"{client_name} uploaded "
                f"'{safe_filename}' "
                f"for case "
                f"{case_code or case_number or 'Case'}."
            ),

        "type":
            "document",

        "status":
            "unread",

        "created_at":
            datetime.utcnow()

    })


    # =====================================================
    # CLIENT NOTIFICATION
    # =====================================================

    notifications.insert_one({

        "user_id":
            user_object_id,

        "case_id":
            case_object_id,

        "document_id":
            result.inserted_id,

        "title":
            "Document Uploaded",

        "message":
            (
                f"Your document "
                f"'{safe_filename}' "
                f"has been uploaded successfully."
            ),

        "type":
            "document",

        "status":
            "unread",

        "created_at":
            datetime.utcnow()

    })


    # =====================================================
    # BACK TO PROFILE
    # =====================================================

    return redirect(
        url_for(
            "auth.profile"
        )
    )


# =========================================================
# DELETE APPOINTMENT
# =========================================================

@auth.route(
    "/delete-appointment/<appointment_id>",
    methods=["POST"]
)
def delete_appointment(
    appointment_id
):

    if "user_id" not in session:

        return redirect(
            url_for("auth.login")
        )


    try:

        appointment_object_id = ObjectId(
            appointment_id
        )

        user_object_id = ObjectId(
            session["user_id"]
        )


        result = appointments.delete_one({

            "_id":
                appointment_object_id,

            "$or": [

                {
                    "user_id":
                        user_object_id
                },

                {
                    "user_id":
                        str(user_object_id)
                }

            ]

        })


        if result.deleted_count:

            notifications.delete_many({

                "appointment_id":
                    appointment_object_id,

                "$or": [

                    {
                        "user_id":
                            user_object_id
                    },

                    {
                        "user_id":
                            str(user_object_id)
                    }

                ]

            })


    except Exception as e:

        print(
            "DELETE APPOINTMENT ERROR:",
            e
        )


    return redirect(
        url_for(
            "auth.profile"
        )
    )


# =========================================================
# VIEW / DOWNLOAD CLIENT DOCUMENT
# =========================================================

@auth.route(
    "/document/<document_id>"
)
def view_document(document_id):

    # -----------------------------------------------------
    # LOGIN
    # -----------------------------------------------------

    if "user_id" not in session:

        return redirect(
            url_for("auth.login")
        )


    # -----------------------------------------------------
    # IDS
    # -----------------------------------------------------

    try:

        user_object_id = ObjectId(
            session["user_id"]
        )

        document_object_id = ObjectId(
            document_id
        )

    except Exception:

        return redirect(
            url_for("auth.profile")
        )


    # -----------------------------------------------------
    # FIND DOCUMENT
    # -----------------------------------------------------

    document = documents.find_one({

        "_id":
            document_object_id,

        "$or": [

            {
                "user_id":
                    user_object_id
            },

            {
                "user_id":
                    str(user_object_id)
            },

            {
                "client_id":
                    user_object_id
            },

            {
                "client_id":
                    str(user_object_id)
            }

        ]

    })


    if not document:

        return redirect(
            url_for("auth.profile")
        )


    # -----------------------------------------------------
    # STORED FILE
    # -----------------------------------------------------

    stored_filename = document.get(
        "stored_filename"
    )


    if not stored_filename:

        return redirect(
            url_for("auth.profile")
        )


    upload_folder = os.path.join(

        os.getcwd(),

        "uploads"

    )


    file_path = os.path.join(

        upload_folder,

        stored_filename

    )


    if not os.path.isfile(
        file_path
    ):

        return redirect(
            url_for("auth.profile")
        )


    # -----------------------------------------------------
    # SEND FILE
    # -----------------------------------------------------

    return send_from_directory(

        upload_folder,

        stored_filename,

        as_attachment=False

    )


# =========================================================
# LOGOUT
# =========================================================

@auth.route(
    "/logout"
)
def logout():
    session.clear()
    return _auth_no_cache(redirect(url_for("index")))


# =========================================================
# FORGOT PASSWORD
# =========================================================

@auth.route(
    "/forgot-password",
    methods=["GET", "POST"]
)
def forgot_password():

    if request.method == "POST":

        email = request.form.get(
            "email",
            ""
        ).strip()


        user = users.find_one({

            "email":
                email

        })


        if not user:

            return render_template(

                "forgot-password.html",

                message=
                    "Email is not registered.",

                category=
                    "error"

            )


        session["reset_user_id"] = str(
            user["_id"]
        )


        return redirect(
            url_for(
                "auth.change_password"
            )
        )


    return render_template(
        "forgot-password.html"
    )


# =========================================================
# CHANGE PASSWORD
# =========================================================

@auth.route(
    "/change-password",
    methods=["GET", "POST"]
)
def change_password():

    if "reset_user_id" not in session:

        return redirect(
            url_for(
                "auth.forgot_password"
            )
        )


    if request.method == "POST":

        new_password = request.form.get(
            "new_password",
            ""
        )

        confirm_password = request.form.get(
            "confirm_password",
            ""
        )


        # -------------------------------------------------
        # REQUIRED
        # -------------------------------------------------

        if not new_password or not confirm_password:

            return render_template(

                "change-password.html",

                message=
                    "Please fill all fields.",

                category=
                    "error"

            )


        # -------------------------------------------------
        # PASSWORD MATCH
        # -------------------------------------------------

        if new_password != confirm_password:

            return render_template(

                "change-password.html",

                message=
                    "Password does not match.",

                category=
                    "error"

            )


        # -------------------------------------------------
        # HASH
        # -------------------------------------------------

        hashed_password = (
            generate_password_hash(
                new_password
            )
        )


        # -------------------------------------------------
        # UPDATE
        # -------------------------------------------------

        try:

            reset_user_id = ObjectId(
                session[
                    "reset_user_id"
                ]
            )

        except Exception:

            session.pop(
                "reset_user_id",
                None
            )

            return redirect(
                url_for(
                    "auth.forgot_password"
                )
            )


        users.update_one(

            {
                "_id":
                    reset_user_id
            },

            {
                "$set": {

                    "password":
                        hashed_password,

                    "updated_at":
                        datetime.utcnow()

                }

            }

        )


        # -------------------------------------------------
        # CLEAR RESET SESSION
        # -------------------------------------------------

        session.pop(
            "reset_user_id",
            None
        )


        return redirect(
            url_for(
                "auth.login"
            )
        )


    return render_template(
        "change-password.html"
    )


