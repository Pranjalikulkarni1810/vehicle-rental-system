"""One branch-staff login per branch is seeded by the importer."""
from app.security import verify_password
from app.seed.import_dataset import STAFF_PASSWORD, admin_users, staff_username


def _branches():
    cities = ["Mysuru", "Bengaluru", "Thiruvananthapuram", "Mysuru"]
    return [{"Branch_ID": 1001 + i, "City": c} for i, c in enumerate(cities)]


def test_username_is_city_letters_only():
    assert staff_username("Thiruvananthapuram") == "staff_thiruvananthapuram"
    assert staff_username("New Delhi") == "staff_newdelhi"


def test_admin_plus_one_staff_per_branch():
    rows = admin_users(_branches())
    assert rows[0]["Username"] == "admin" and rows[0]["Branch_ID"] is None
    staff = rows[1:]
    assert len(staff) == 4
    assert {r["Branch_ID"] for r in staff} == {1001, 1002, 1003, 1004}
    assert all(r["Role"] == "BranchStaff" for r in staff)
    # staff_bengaluru keeps Admin_ID 2 (demo, docs and e2e use it)
    assert staff[0]["Username"] == "staff_bengaluru" and staff[0]["Admin_ID"] == 2
    names = [r["Username"] for r in rows]
    assert len(names) == len(set(names))
    assert "staff_mysuru_1004" in names  # second branch in the same city
    assert [r["Admin_ID"] for r in rows] == list(range(1, len(rows) + 1))
    assert verify_password(STAFF_PASSWORD, staff[2]["Password_Hash"])
