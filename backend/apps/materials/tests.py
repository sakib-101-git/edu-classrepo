from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from apps.academics.models import Faculty
from apps.common.testing import ApiTestCase

from . import storage
from .models import Material

R2 = {
    "R2_ENDPOINT": "https://acc.r2.cloudflarestorage.com",
    "R2_ACCESS_KEY": "key",
    "R2_SECRET_KEY": "secret",
    "R2_BUCKET": "bucket",
    "R2_PUBLIC_URL": "https://pub-test.r2.dev",
}


def pdf(name="notes.pdf"):
    return SimpleUploadedFile(name, b"%PDF-1.4 test", content_type="application/pdf")


class MaterialTestCase(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.course = self.make_course()
        self.teacher = self.make_faculty()
        self.student = self.make_user()
        self.other = self.make_user(email="other@eastdelta.edu.bd")
        self.admin = self.make_admin()

    def add_material(self, uploader, status=Material.Status.APPROVED, name="file.pdf"):
        return Material.objects.create(
            course=self.course, faculty=self.teacher, uploader=uploader, file_name=name,
            file_url=f"https://pub-test.r2.dev/materials/{name}", file_size=10,
            content_type="application/pdf", status=status,
        )

    def list_names(self):
        res = self.client.get(f"/api/materials/course/{self.course.id}")
        self.assertEqual(res.status_code, 200)
        return sorted(m["fileName"] for m in res.json()["content"])


class UploadTests(MaterialTestCase):
    def upload(self, **fields):
        body = {"file": pdf(), "courseId": str(self.course.id), "facultyId": str(self.teacher.id)}
        body.update(fields)
        with mock.patch.object(storage, "upload_material", return_value="https://pub-test.r2.dev/m/x.pdf") as up:
            res = self.client.post("/api/materials/upload", body, format="multipart")
        return res, up

    def test_student_upload_waits_for_approval(self):
        self.login_as(self.student)
        res, up = self.upload()
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.json()["status"], "PENDING")
        up.assert_called_once()
        material = Material.objects.get()
        self.assertEqual(material.uploader, self.student)
        self.assertEqual(material.faculty, self.teacher)
        self.assertEqual(material.file_name, "notes.pdf")

    def test_admin_upload_goes_live(self):
        self.login_as(self.admin)
        res, _ = self.upload()
        self.assertEqual(res.json()["status"], "APPROVED")

    def test_upload_can_add_a_new_faculty_member(self):
        self.login_as(self.student)
        res, _ = self.upload(facultyId="", facultyShortForm="XYZ", facultyName="Ms. X. Y. Z.")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(Material.objects.get().faculty, Faculty.objects.get(short_form="XYZ"))

    def test_upload_rejects_bad_input(self):
        self.login_as(self.student)
        exe = SimpleUploadedFile("run.exe", b"MZ", content_type="application/x-msdownload")
        self.assertEqual(self.upload(file=exe)[0].status_code, 400)
        self.assertEqual(self.upload(courseId="not-a-uuid")[0].status_code, 400)
        self.assertEqual(self.upload(facultyId="not-a-uuid")[0].status_code, 400)
        self.assertFalse(Material.objects.exists())

    def test_upload_requires_login(self):
        res, up = self.upload()
        self.assertEqual(res.status_code, 401)
        up.assert_not_called()

    def test_upload_without_storage_configured_is_a_clear_503(self):
        self.login_as(self.student)
        body = {"file": pdf(), "courseId": str(self.course.id), "facultyId": str(self.teacher.id)}
        res = self.client.post("/api/materials/upload", body, format="multipart")
        self.assertEqual(res.status_code, 503)
        self.assertFalse(Material.objects.exists())

    @override_settings(**R2)
    def test_upload_sends_the_file_to_r2(self):
        client = mock.Mock()
        self.login_as(self.student)
        with mock.patch.object(storage, "boto3") as boto3:
            boto3.client.return_value = client
            body = {"file": pdf(), "courseId": str(self.course.id), "facultyId": str(self.teacher.id)}
            res = self.client.post("/api/materials/upload", body, format="multipart")
        self.assertEqual(res.status_code, 201)
        args, kwargs = client.upload_fileobj.call_args
        self.assertEqual(args[1], "bucket")
        self.assertTrue(args[2].startswith(f"materials/{self.course.id}/{self.student.id}/"))
        self.assertEqual(kwargs["ExtraArgs"], {"ContentType": "application/pdf"})
        self.assertTrue(Material.objects.get().file_url.startswith("https://pub-test.r2.dev/materials/"))


class VisibilityTests(MaterialTestCase):
    def setUp(self):
        super().setUp()
        self.add_material(self.other, name="approved.pdf")
        self.add_material(self.student, Material.Status.PENDING, name="mine-pending.pdf")
        self.add_material(self.other, Material.Status.PENDING, name="theirs-pending.pdf")

    def test_anonymous_sees_only_approved(self):
        self.assertEqual(self.list_names(), ["approved.pdf"])

    def test_student_also_sees_own_pending_upload(self):
        self.login_as(self.student)
        self.assertEqual(self.list_names(), ["approved.pdf", "mine-pending.pdf"])

    def test_admin_sees_everything(self):
        self.login_as(self.admin)
        self.assertEqual(len(self.list_names()), 3)

    def test_faculty_filter(self):
        other_teacher = self.make_faculty(short_form="QQQ", name="Q")
        res = self.client.get(f"/api/materials/course/{self.course.id}?facultyId={other_teacher.id}")
        self.assertEqual(res.json()["content"], [])

    def test_pending_queue_is_admin_only(self):
        self.login_as(self.student)
        self.assertEqual(self.client.get("/api/materials/pending").status_code, 403)
        self.login_as(self.admin)
        names = sorted(m["fileName"] for m in self.client.get("/api/materials/pending").json()["content"])
        self.assertEqual(names, ["mine-pending.pdf", "theirs-pending.pdf"])


class ModerationTests(MaterialTestCase):
    def test_admin_approves_renames_and_rejects(self):
        pending = self.add_material(self.student, Material.Status.PENDING)
        self.login_as(self.admin)

        self.assertEqual(self.client.put(f"/api/materials/{pending.id}/approve").status_code, 204)
        pending.refresh_from_db()
        self.assertEqual(pending.status, Material.Status.APPROVED)

        res = self.client.put(f"/api/materials/{pending.id}/rename", {"fileName": "Week 1.pdf"}, format="json")
        self.assertEqual(res.status_code, 204)
        pending.refresh_from_db()
        self.assertEqual(pending.file_name, "Week 1.pdf")

        with mock.patch.object(storage, "delete_by_url") as delete:
            self.assertEqual(self.client.put(f"/api/materials/{pending.id}/reject").status_code, 204)
        delete.assert_called_once_with(pending.file_url)
        self.assertFalse(Material.objects.exists())

    def test_students_cannot_moderate(self):
        pending = self.add_material(self.other, Material.Status.PENDING)
        self.login_as(self.student)
        for action in ("approve", "reject", "rename"):
            self.assertEqual(self.client.put(f"/api/materials/{pending.id}/{action}").status_code, 403)

    def test_delete_own_upload_only(self):
        mine = self.add_material(self.student)
        theirs = self.add_material(self.other)
        self.login_as(self.student)
        with mock.patch.object(storage, "delete_by_url"):
            self.assertEqual(self.client.delete(f"/api/materials/{theirs.id}").status_code, 403)
            self.assertEqual(self.client.delete(f"/api/materials/{mine.id}").status_code, 204)
        self.assertEqual(list(Material.objects.all()), [theirs])

    def test_admin_can_delete_any_upload(self):
        theirs = self.add_material(self.other)
        self.login_as(self.admin)
        with mock.patch.object(storage, "delete_by_url"):
            self.assertEqual(self.client.delete(f"/api/materials/{theirs.id}").status_code, 204)

    @override_settings(**R2)
    def test_delete_by_url_removes_the_r2_object(self):
        client = mock.Mock()
        with mock.patch.object(storage, "boto3") as boto3:
            boto3.client.return_value = client
            storage.delete_by_url("https://pub-test.r2.dev/materials/a/b/c.pdf")
            storage.delete_by_url("https://elsewhere.example/c.pdf")  # not ours: ignored
        client.delete_object.assert_called_once_with(Bucket="bucket", Key="materials/a/b/c.pdf")
