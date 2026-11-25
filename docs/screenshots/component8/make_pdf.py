"""Build Component8_Validation_Screenshots.pdf (A4) from the PNGs in this folder.
Run:  python make_pdf.py   (needs reportlab and Pillow)"""
from pathlib import Path

from PIL import Image
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Image as RLImage
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer

HERE = Path(__file__).parent
GREEN, GREY = HexColor("#173F35"), HexColor("#414845")
H = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=13, textColor=GREEN, spaceAfter=4)
T = ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=10.5, textColor=GREEN, spaceBefore=6, spaceAfter=3)
C = ParagraphStyle("c", fontName="Helvetica", fontSize=8.8, leading=11.5, textColor=GREY, spaceBefore=3)

SHOTS = [
    ("01_register_field_validation.png", "Figure 1. Registration form: field validation in the browser",
     "Every field has a rule (zod schema, the same rules as the server's pydantic schema): name length, Indian "
     "mobile number (10 digits starting 6-9), email format, password strength (8+ characters, a letter and a "
     "digit), licence number pattern and a licence that must not be expired. Invalid fields turn red and the "
     "message is linked to the field (aria-invalid / aria-describedby)."),
    ("02_register_duplicate_email_server.png", "Figure 2. Registration: server-side check for an existing email",
     "The form itself is valid, so the browser sends it, but the API checks the database and refuses with "
     "HTTP 409 EMAIL_TAKEN. The UNIQUE constraints on Email, Phone and Licence_No back this up in MySQL."),
    ("03_login_wrong_password.png", "Figure 3. Login: wrong password (security)",
     "Passwords are stored only as bcrypt hashes and compared on the server. The reply (401 BAD_CREDENTIALS) does "
     "not say whether the email or the password was wrong, so accounts cannot be discovered by guessing."),
    ("04_search_form_validation.png", "Figure 4. Search form: business-rule validation",
     "Pickup branch is required, the end time must be after the start time and the distance must be positive. "
     "Drivers can only be requested for four-wheelers. Search is blocked until every rule passes."),
    ("05_staff_role_restricted.png", "Figure 5. Role-based access control (security)",
     "Branch staff (staff_bengaluru) see only Bookings & trips, and only for their own branch. Opening an "
     "admin page such as /admin/fleet sends them back here; the API also refuses admin calls with 403 FORBIDDEN, "
     "and a staff member acting on another branch gets WRONG_BRANCH."),
    ("06_api_requires_login.png", "Figure 6. API without a login token (security)",
     "Calling an admin endpoint directly, without the signed JWT (valid 60 minutes), returns 401 "
     "NOT_AUTHENTICATED. Security does not depend on the browser hiding buttons."),
    ("07_database_constraints_triggers.png", "Figure 7. Validation inside MySQL: procedures, triggers and constraints",
     "The last line of defence: the stored procedure refuses a double booking (row lock + VEHICLE_OVERLAP), a "
     "trigger refuses rating an unfinished trip, CHECK constraints refuse a score of 9 and a booking that ends "
     "before it starts, and a UNIQUE key refuses a duplicate email. Output from the MySQL client on the test database."),
]


def image(path: Path, max_w: float, max_h: float) -> RLImage:
    w, h = Image.open(path).size
    s = min(max_w / w, max_h / h)
    return RLImage(str(path), width=w * s, height=h * s)


doc = SimpleDocTemplate(str(HERE / "Component8_Validation_Screenshots.pdf"), pagesize=A4,
                        leftMargin=40, rightMargin=40, topMargin=36, bottomMargin=36,
                        title="Component 8: Design of forms, Security and Validation")
W = A4[0] - 80
story = [Paragraph("Component 8: Design of forms, Security and Validation", H),
         Paragraph("Intelligent Vehicle Rental System (ROVE): validation screenshots. Every input is checked in "
                   "three layers: the browser (instant feedback), the API (cannot be bypassed) and MySQL "
                   "(constraints, triggers, procedures).", C), Spacer(1, 4)]
per_page = [[0, 1], [2, 3], [4, 5], [6]]
for i, group in enumerate(per_page):
    for k in group:
        f, title, cap = SHOTS[k]
        max_h = 262 if len(group) == 2 else 520
        if k == 5:
            max_h = 90
        story.append(KeepTogether([Paragraph(title, T), image(HERE / f, W, max_h), Paragraph(cap, C), Spacer(1, 8)]))
    if i < len(per_page) - 1:
        story.append(PageBreak())
doc.build(story)
print("written", HERE / "Component8_Validation_Screenshots.pdf")
