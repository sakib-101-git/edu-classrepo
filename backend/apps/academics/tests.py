from apps.common.testing import ApiTestCase

from .models import Course, Enrollment


class CourseCatalogTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.c111 = self.make_course("CSE 111", "Programming Language I")
        self.c221 = self.make_course("CSE 221", "Algorithms")
        self.bba101 = self.make_course("BBA 101", "Principles of Management", department=self.bba)
        self.teacher = self.make_faculty()
        self.c111.faculty.add(self.teacher)

    def test_course_list_is_public_and_paginated_like_spring(self):
        res = self.client.get("/api/courses?size=2")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["totalElements"], 3)
        self.assertEqual(body["totalPages"], 2)
        self.assertEqual(body["number"], 0)
        self.assertEqual([c["code"] for c in body["content"]], ["BBA 101", "CSE 111"])

        page2 = self.client.get("/api/courses?size=2&page=1").json()
        self.assertEqual([c["code"] for c in page2["content"]], ["CSE 221"])

        past_end = self.client.get("/api/courses?size=2&page=9")
        self.assertEqual(past_end.status_code, 200)
        self.assertEqual(past_end.json()["content"], [])

    def test_search_and_department_filter(self):
        codes = lambda res: [c["code"] for c in res.json()["content"]]  # noqa: E731
        self.assertEqual(codes(self.client.get("/api/courses?search=algo")), ["CSE 221"])
        self.assertEqual(codes(self.client.get("/api/courses?dept=bba")), ["BBA 101"])

    def test_course_detail_by_slug_or_id(self):
        by_slug = self.client.get("/api/courses/cse-111")
        self.assertEqual(by_slug.status_code, 200)
        body = by_slug.json()
        self.assertEqual(body["id"], str(self.c111.id))
        self.assertEqual(body["creditHours"], 3.0)
        self.assertEqual(body["faculty"][0]["shortForm"], "ABC")

        self.assertEqual(self.client.get(f"/api/courses/{self.c111.id}").status_code, 200)
        self.assertEqual(self.client.get("/api/courses/nope-999").status_code, 404)

    def test_departments_and_faculty_lists(self):
        self.assertEqual([d["code"] for d in self.client.get("/api/departments").json()], ["BBA", "CSE"])
        faculty = self.client.get("/api/faculty?dept=cse").json()
        self.assertEqual([f["shortForm"] for f in faculty], ["ABC"])
        self.assertEqual(self.client.get("/api/faculty?dept=bba").json(), [])
        self.assertEqual(self.client.get(f"/api/faculty/{self.teacher.id}").json()["name"], "Dr. A. B. C.")


class CourseAdminTests(ApiTestCase):
    body = {"code": "cse 311", "title": "Database Systems", "departmentCode": "CSE", "creditHours": 3}

    def test_only_admins_create_courses(self):
        self.assertEqual(self.client.post("/api/courses", self.body, format="json").status_code, 401)
        self.login_as(self.make_user())
        self.assertEqual(self.client.post("/api/courses", self.body, format="json").status_code, 403)
        self.assertFalse(Course.objects.exists())

    def test_admin_creates_and_deletes_a_course(self):
        self.login_as(self.make_admin())
        res = self.client.post("/api/courses", self.body, format="json")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.json()["code"], "CSE 311")
        self.assertEqual(res.json()["department"]["code"], "CSE")

        self.assertEqual(self.client.post("/api/courses", self.body, format="json").status_code, 409)

        course_id = res.json()["id"]
        self.assertEqual(self.client.delete(f"/api/courses/{course_id}").status_code, 204)
        self.assertFalse(Course.objects.exists())

    def test_create_validates_input(self):
        self.login_as(self.make_admin())
        bad_dept = dict(self.body, departmentCode="XYZ")
        self.assertEqual(self.client.post("/api/courses", bad_dept, format="json").status_code, 400)
        bad_credits = dict(self.body, creditHours="three")
        self.assertEqual(self.client.post("/api/courses", bad_credits, format="json").status_code, 400)
        missing = {"code": "CSE 1"}
        res = self.client.post("/api/courses", missing, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("required", res.json()["detail"])

    def test_students_cannot_delete_courses(self):
        course = self.make_course()
        self.login_as(self.make_user())
        self.assertEqual(self.client.delete(f"/api/courses/{course.id}").status_code, 403)


class EnrollmentTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.course = self.make_course()
        self.user = self.make_user()

    def test_enroll_requires_login(self):
        self.assertEqual(self.client.post(f"/api/courses/{self.course.id}/enroll").status_code, 401)

    def test_enroll_list_and_unenroll(self):
        self.login_as(self.user)
        res = self.client.post(f"/api/courses/{self.course.id}/enroll")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["message"], "Enrolled in CSE 111")
        self.assertEqual(self.client.post(f"/api/courses/{self.course.id}/enroll").status_code, 409)

        enrolled = self.client.get("/api/courses/enrolled").json()
        self.assertEqual([c["code"] for c in enrolled], ["CSE 111"])

        self.assertEqual(self.client.delete(f"/api/courses/{self.course.id}/enroll").status_code, 204)
        self.assertFalse(Enrollment.objects.exists())
        self.assertEqual(self.client.get("/api/courses/enrolled").json(), [])
