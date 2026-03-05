from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient
from .models import Project, Transcript
import io


class TranscriptAPITest(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_upload_and_summary(self):
        content = "Speaker1: hello\n2023-05-01 meeting text"
        file_obj = io.BytesIO(content.encode('utf-8'))
        file_obj.name = 'meeting.txt'

        response = self.client.post(
            reverse('upload_transcript'),
            {'project': 'TestProj', 'files': [file_obj]},
            format='multipart'
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['project'], 'TestProj')
        self.assertEqual(len(data['files']), 1)
        summary = data['files'][0]
        self.assertEqual(summary['file_name'], 'meeting.txt')
        self.assertEqual(summary['meeting_date'], '2023-05-01')
        self.assertEqual(summary['speaker_count'], 1)
        self.assertGreater(summary['word_count'], 0)

        # verify in database
        proj = Project.objects.get(name='TestProj')
        self.assertEqual(proj.transcripts.count(), 1)

    def test_list_transcripts_filters(self):
        proj = Project.objects.create(name='ABC')
        Transcript.objects.create(
            project=proj,
            file_name='a.txt',
            content='x',
            meeting_date='2022-01-01',
            speaker_count=2,
            word_count=5,
        )
        Transcript.objects.create(
            project=proj,
            file_name='b.txt',
            content='y',
            meeting_date='2022-01-02',
            speaker_count=1,
            word_count=3,
        )

        # no filter returns both grouped
        response = self.client.get(reverse('list_transcripts'))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn('ABC', data)
        self.assertEqual(len(data['ABC']), 2)

        # filter by date
        response = self.client.get(reverse('list_transcripts'), {'date': '2022-01-02'})
        data = response.json()
        self.assertEqual(len(data['ABC']), 1)
        self.assertEqual(data['ABC'][0]['file_name'], 'b.txt')

        # filter by project name
        response = self.client.get(reverse('list_transcripts'), {'project': 'ABC'})
        data = response.json()
        self.assertEqual(len(data['ABC']), 2)

    def test_extraction_endpoints(self):
        # upload a transcript containing decisions and actions
        content = (
            "Alice: we decided to purchase the new software\n"
            "Bob: Charlie will send the proposal by 2023-12-01\n"
            "Decision: postpone launch\n"
        )
        file_obj = io.BytesIO(content.encode('utf-8'))
        file_obj.name = 'meeting2.txt'
        resp = self.client.post(
            reverse('upload_transcript'),
            {'project': 'X', 'files': [file_obj]},
            format='multipart'
        )
        self.assertEqual(resp.status_code, 200)
        summary = resp.json()['files'][0]
        self.assertIn('decisions', summary)
        self.assertTrue(len(summary['decisions']) >= 1)
        self.assertIn('action_items', summary)
        self.assertTrue(len(summary['action_items']) >= 1)

        # get id of transcript
        t = Transcript.objects.get(file_name='meeting2.txt')
        # fetch via API
        response = self.client.get(reverse('transcript_items', args=[t.id]))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(len(data['decisions']) >= 1)
        self.assertTrue(len(data['action_items']) >= 1)

        # test CSV export
        response = self.client.get(reverse('export_items', args=[t.id]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'text/csv')
        content = response.content.decode('utf-8')
        self.assertIn('Type,Text,Responsible,Due Date', content)

