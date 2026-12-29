#!/usr/bin/env python3
"""Import the reviewed course snapshot using admin APIs. Safe to rerun: matches chapter/title/text.
Run from project root with .env configured. Does not modify historical attempts or rooms.
"""
import json
import os
import http.cookiejar
import urllib.request
import re
import runpy
from pathlib import Path

root = Path(__file__).resolve().parents[1]
source = json.loads((root / 'content/course-2019.json').read_text())
runpy.run_path(str(root / 'scripts/validate-course.py'))['validate'](source)
env = dict(line.split('=', 1) for line in (root / '.env').read_text().splitlines()
           if '=' in line and not line.startswith('#'))
base = os.environ.get('VJU_URL', 'http://localhost:3000').rstrip('/')
client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
csrf = ''


def call(path, body=None, method=None):
    req = urllib.request.Request(base + '/api' + path,
        data=json.dumps(body).encode() if body is not None else None,
        method=method or ('POST' if body is not None else 'GET'),
        headers={'Content-Type': 'application/json', 'Origin': base, 'X-CSRF-Token': csrf,
                 'User-Agent': 'vju-quiz-admin-cli/1.0'})
    with client.open(req, timeout=60) as r:
        return json.load(r)


actor = call('/auth/login', {'username': env.get('ADMIN_USERNAME', 'admin123@gmail.com'), 'password': env['ADMIN_PASSWORD']})
csrf = actor['csrf']
assert actor['role'] == 'ADMIN'
old_chapters = call('/admin/chapters')
chapter_ids = {}
for n, title in enumerate(source['chapters'], 1):
    title = f'Chương {n}. {title}'
    existing = next((c for c in old_chapters if c['title'] == title), None)
    description = ('100 câu ôn tập · ' +
                   ('Gồm câu Blooket được cung cấp và câu tự biên soạn theo giáo trình 2019.' if n < 3 else
                    '50 câu CSV Nhóm 7 về lập kế hoạch và 50 câu tự biên soạn về ra quyết định.' if n == 3 else
                    '25 câu bộ ôn tập Chức năng lãnh đạo và 75 câu tự biên soạn theo giáo trình 2019.' if n == 5 else
                    'Tự biên soạn theo giáo trình 2019, có lời giải và trang tham khảo.'))
    chapter = existing or call('/admin/chapters', {
        'title': title, 'position': n, 'status': 'PUBLISHED',
        'description': description})
    if existing and existing['description'] != description:
        chapter = call('/admin/chapters/' + existing['id'], existing | {'description': description}, 'PUT')
    chapter_ids[n] = chapter['id']
existing_questions = call('/admin/questions')
known = {(q['chapterId'], q['text']): q for q in existing_questions}
pending = []
updated_now = 0
for q in source['questions']:
    chapter_id = chapter_ids[q['chapter']]
    payload = {k: q[k] for k in ('text', 'options', 'correct', 'explanation', 'difficulty')} | {
        'chapterId': chapter_id, 'status': 'PUBLISHED', 'imageUrl': ''}
    prev = known.get((chapter_id, q['text']))
    if prev is None:
        pending.append(payload)
    elif any(prev[k] != payload[k] for k in ('options', 'correct', 'explanation', 'difficulty', 'status')):
        call('/admin/questions/' + prev['id'], prev | payload, 'PUT')
        updated_now += 1
for i in range(0, len(pending), 200):
    call('/admin/import/commit', pending[i:i + 200])
all_questions = call('/admin/questions')
questions_by_id = {q['id']: q for q in all_questions}
quizzes = call('/admin/quizzes')
for n, title in enumerate(source['chapters'], 1):
    quiz_title = f'Chương {n} · {title}'
    chapter_texts = {q['text'] for q in source['questions'] if q['chapter'] == n}
    ids = [q['id'] for q in all_questions if q['chapterId'] == chapter_ids[n] and q['text'] in chapter_texts and q['status'] == 'PUBLISHED']
    assert len(ids) == 100, f'Chương {n} cần đúng 100 câu đã xuất bản'
    description = '100 câu ôn tập · Có câu hiểu bản chất và tình huống vận dụng. Nguồn và lời giải theo từng câu; không phải đề thi chính thức.'
    current = next((q for q in quizzes if q['title'] == quiz_title and q['status'] == 'PUBLISHED'), None)
    snapshot_fields = ('text', 'options', 'correct', 'explanation', 'difficulty', 'imageUrl')
    snapshot_current = current and all(
        q['id'] in questions_by_id and all(q[field] == questions_by_id[q['id']][field] for field in snapshot_fields)
        for q in current['questions'])
    if current and {q['id'] for q in current['questions']} == set(ids) and current['description'] == description and snapshot_current:
        continue
    # A new published version archives the old version; its snapshots and results remain intact.
    previous = current or max((q for q in quizzes if q['title'] == quiz_title), key=lambda q: q['version'], default=None)
    call('/admin/quizzes' + ('/' + previous['id'] if previous else ''), {'title': quiz_title,
        'description': description,
        'status': 'PUBLISHED', 'questionIds': ids, 'timeLimitSeconds': 4000,
        'questionSeconds': 30, 'shuffle': True}, 'PUT' if previous else 'POST')

group_title = 'Nhóm 7 · Lập kế hoạch · 50 câu'
group_texts = {q['text'] for q in source['questions'] if q['source'] == 'csv-nhom7'}
group_ids = [q['id'] for q in all_questions if q['chapterId'] == chapter_ids[3] and q['text'] in group_texts and q['status'] == 'PUBLISHED']
assert len(group_ids) == 50, 'Bộ Nhóm 7 cần đủ 50 câu trước khi xuất bản'
group_desc = 'Nguồn: Nhom 7 - Quizz.csv · Đã nâng độ khó & cân bằng phương án nhiễu'
current_group = next((q for q in quizzes if q['title'] == group_title and q['status'] == 'PUBLISHED'), None)
snapshot_fields = ('text', 'options', 'correct', 'explanation', 'difficulty', 'imageUrl')
group_snapshot_ok = current_group and {q['id'] for q in current_group['questions']} == set(group_ids) and all(
    q['id'] in questions_by_id and all(q[field] == questions_by_id[q['id']][field] for field in snapshot_fields)
    for q in current_group['questions'])
if not (current_group and current_group['description'] == group_desc and group_snapshot_ok):
    prev_group = current_group or max((q for q in quizzes if q['title'] == group_title), key=lambda q: q['version'], default=None)
    call('/admin/quizzes' + ('/' + prev_group['id'] if prev_group else ''), {'title': group_title,
        'description': group_desc,
        'status': 'PUBLISHED', 'questionIds': group_ids, 'timeLimitSeconds': 2000,
        'questionSeconds': 30, 'shuffle': True}, 'PUT' if prev_group else 'POST')

ch5_quiz_title = 'Chương 5 · Chức năng lãnh đạo · 25 câu'
ch5_by_text = {q['text']: q['id'] for q in all_questions if q['chapterId'] == chapter_ids[5] and q['status'] == 'PUBLISHED'}
ch5_source_qs = sorted((q for q in source['questions'] if q['source'] == 'bo-cau-hoi-ch5'), key=lambda q: q['sourceQuestion'])
ch5_ids = [ch5_by_text[q['text']] for q in ch5_source_qs if q['text'] in ch5_by_text]
assert len(ch5_ids) == 25, 'Bộ Chương 5 · 25 câu cần đủ 25 câu trước khi xuất bản'
ch5_desc = '25 câu ôn tập Chương 5 (4 dễ · 11 trung bình · 10 khó · nâng vận dụng) · Nguồn: Giáo trình Khoa học quản lý đại cương (2019), tr.172–198.'
current_ch5 = next((q for q in quizzes if q['title'] == ch5_quiz_title and q['status'] == 'PUBLISHED'), None)
snapshot_fields = ('text', 'options', 'correct', 'explanation', 'difficulty', 'imageUrl')
ch5_snapshot_ok = current_ch5 and [q['id'] for q in current_ch5['questions']] == ch5_ids and all(
    q['id'] in questions_by_id and all(q[field] == questions_by_id[q['id']][field] for field in snapshot_fields)
    for q in current_ch5['questions'])
if not (current_ch5 and current_ch5['description'] == ch5_desc and ch5_snapshot_ok):
    prev_ch5 = max((q for q in quizzes if q['title'] == ch5_quiz_title), key=lambda q: q['version'], default=None)
    call('/admin/quizzes' + ('/' + prev_ch5['id'] if prev_ch5 else ''), {'title': ch5_quiz_title,
        'description': ch5_desc,
        'status': 'PUBLISHED', 'questionIds': ch5_ids, 'timeLimitSeconds': 1000,
        'questionSeconds': 30, 'shuffle': True}, 'PUT' if prev_ch5 else 'POST')

hard_quiz_title = 'Bộ đề Khó · Tổng hợp 8 chương · 100 câu'
sit_rx = re.compile(
    r'(tình huống|giả sử|một công ty|một doanh nghiệp|một trưởng phòng|một nhà quản lý|'
    r'một nhóm|một đơn vị|khi một|nếu một|trường hợp|trong bối cảnh|một bệnh viện|'
    r'một trường|một nhà máy|một dự án|một cửa hàng|một ngân hàng|một tổ chức|'
    r'một phòng ban|một giám đốc|một quản lý|một nhân viên|một cơ quan|một lãnh đạo|'
    r'một xưởng|một đội|một trung tâm|một chi nhánh|một bộ phận|một tập đoàn|'
    r'một trưởng nhóm|một tổng giám đốc|một phó giám đốc|ban giám đốc|doanh nghiệp [A-Z]|'
    r'công ty [A-Z]|phòng [a-zà-ỹ]+ (gặp|đang|bị|phát hiện|muốn|cần|triển khai|đề xuất)|'
    r'khi triển khai|khi xảy ra|khi phát hiện|trước biến động|trước áp lực|sau khi sáp nhập|'
    r'sau khi mở rộng|đứng trước)', re.I)
abs_rx = re.compile(
    r'\b(chỉ|hoàn toàn|tuyệt đối|không bao giờ|không cần|bỏ qua|duy nhất|luôn luôn|'
    r'mọi lúc|không có bất kỳ|chỉ cần|loại bỏ|không liên quan|tự ý|độc đoán|'
    r'máy móc|cứng nhắc|không thay đổi|mọi trường hợp|bắt buộc phải|không hề)\b', re.I)
hard_quotas = {1: 13, 2: 12, 3: 13, 4: 12, 5: 13, 6: 12, 7: 12, 8: 13}
pub_by_key = {(q['chapterId'], q['text']): q['id'] for q in all_questions if q['status'] == 'PUBLISHED'}
hard_ids = []
for n in range(1, 9):
    pool = [q for q in source['questions']
            if q['chapter'] == n and q['difficulty'] == 'HARD' and sit_rx.search(q['text'])]
    pool.sort(key=lambda q: (
        int(any(abs_rx.search(o) for o in q['options'])),
        max(len(o.strip()) for o in q['options']) - min(len(o.strip()) for o in q['options']),
        -len(q['text'])))
    hard_ids.extend(pub_by_key[chapter_ids[n], q['text']] for q in pool[:hard_quotas[n]])
assert len(hard_ids) == 100, 'Bộ đề Khó cần đủ 100 câu đã xuất bản'
hard_desc = '100 câu mức Khó chọn lọc đều 8 chương (100% tình huống vận dụng & phân tích chuyên sâu, không đoán mẹo) · Nguồn: Giáo trình Khoa học quản lý đại cương (2019).'
current_hard = next((q for q in quizzes if q['title'] == hard_quiz_title and q['status'] == 'PUBLISHED'), None)
hard_snapshot_ok = current_hard and {q['id'] for q in current_hard['questions']} == set(hard_ids) and all(
    q['id'] in questions_by_id and all(q[field] == questions_by_id[q['id']][field] for field in snapshot_fields)
    for q in current_hard['questions'])
if not (current_hard and current_hard['description'] == hard_desc and hard_snapshot_ok):
    prev_hard = max((q for q in quizzes if q['title'] == hard_quiz_title), key=lambda q: q['version'], default=None)
    call('/admin/quizzes' + ('/' + prev_hard['id'] if prev_hard else ''), {'title': hard_quiz_title,
        'description': hard_desc,
        'status': 'PUBLISHED', 'questionIds': hard_ids, 'timeLimitSeconds': 4000,
        'questionSeconds': 35, 'shuffle': True}, 'PUT' if prev_hard else 'POST')

# Archive superseded basic/expanded questions only after replacement quizzes were published.
archive = json.loads((root / 'content/archived-basic-questions.json').read_text())
superseded = {(chapter_ids[q['chapter']], q['text']) for q in archive['questions']}
archived_now = 0
for q in all_questions:
    if (q['chapterId'], q['text']) in superseded and q['status'] != 'ARCHIVED':
        call('/admin/questions/' + q['id'], q | {'status': 'ARCHIVED'}, 'PUT')
        archived_now += 1

# Archive only the original, explicitly labelled demo content, after successful import.
demo = {c['id'] for c in old_chapters if c['description'] == 'Dữ liệu minh họa · Cần đối chiếu giáo trình trước khi sử dụng chính thức.'}
for q in quizzes:
    if q['status'] == 'PUBLISHED' and q['description'] == 'Bộ câu hỏi minh họa':
        call('/admin/quizzes/' + q['id'], {
            'title': q['title'], 'description': q['description'], 'status': 'ARCHIVED',
            'questionIds': [x['id'] for x in q['questions']], 'shuffle': q['shuffle'],
            'timeLimitSeconds': q['timeLimitSeconds'], 'questionSeconds': q['questionSeconds']}, 'PUT')
for c in old_chapters:
    if c['id'] in demo:
        call('/admin/chapters/' + c['id'], c | {'status': 'ARCHIVED'}, 'PUT')
for q in existing_questions:
    if q['chapterId'] in demo:
        call('/admin/questions/' + q['id'], q | {'status': 'ARCHIVED'}, 'PUT')
catalog = call('/catalog')
result = {'chapters': len(chapter_ids), 'importedNow': len(pending), 'updatedNow': updated_now, 'archivedNow': archived_now,
          'publishedQuizzes': len(catalog['quizzes']),
          'courseQuestions': sum(c['count'] for c in catalog['chapters'] if c['id'] in chapter_ids.values()),
          'chapterCounts': {n: next(c['count'] for c in catalog['chapters'] if c['id'] == chapter_ids[n]) for n in chapter_ids},
          'chapterIds': chapter_ids}
assert result['courseQuestions'] == 800 and all(v == 100 for v in result['chapterCounts'].values()), result
assert result['publishedQuizzes'] >= 10, result
(root / 'work').mkdir(exist_ok=True)
(root / 'work/course-import.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
call('/auth/logout', {})
print(json.dumps(result | {'chapterIds': 'saved in work/course-import.json'}, ensure_ascii=False))
