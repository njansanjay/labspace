import io
import secrets
import tempfile
import zipfile
import logging
from pathlib import Path
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.hashers import check_password, make_password
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.http import FileResponse, Http404, HttpResponse
from django.http import JsonResponse
from django.core.management import call_command
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from django.views.decorators.csrf import csrf_exempt

from .forms import CreateSpaceForm, NoteForm, OpenSpaceForm, SpaceFileForm
from .models import Note, Space, SpaceFile


@csrf_exempt
@require_POST
@never_cache
def cleanup_rooms(request):
    token = settings.CLEANUP_TOKEN
    if len(token) < 32:
        return JsonResponse({'error': 'Scheduled cleanup is not configured.'}, status=503)
    supplied = request.headers.get('Authorization', '')
    if not secrets.compare_digest(supplied.encode(), ('Bearer ' + token).encode()):
        return JsonResponse({'error': 'Unauthorized.'}, status=403)
    try:
        output = io.StringIO()
        call_command('cleanup_expired_rooms', stdout=output)
        call_command('clearsessions', stdout=output)
    except Exception as error:
        logging.getLogger(__name__).error('Scheduled cleanup failed (%s).', type(error).__name__)
        return JsonResponse({'error': 'Cleanup failed; retry later.'}, status=503)
    return JsonResponse({'result': output.getvalue().strip()})


def limited(request, action, maximum):
    # Do not trust client-provided forwarding headers.
    key = salted_hmac('room-limit', action + request.META.get('REMOTE_ADDR', '')).hexdigest()
    cache.add(key, 0, timeout=600)
    try:
        attempts = cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=600)
        attempts = 1
    return attempts > maximum


def room_required(view):
    @wraps(view)
    @never_cache
    def wrapped(request, space_id, *args, **kwargs):
        space_id = space_id.lower()
        if request.session.get('space_id') != space_id:
            return redirect('open_space')
        space = get_object_or_404(Space, space_id=space_id)
        if space.is_expired:
            request.session.pop('space_id', None)
            return HttpResponse('This room expired. Its contents are no longer available.', status=410)
        request.room = space
        return view(request, space_id, *args, **kwargs)
    return wrapped


def unlock(request, space):
    request.session.cycle_key()
    request.session['space_id'] = space.space_id
    request.session.set_expiry(0)


def home(request):
    return render(request, 'core/home.html', {'create_form': CreateSpaceForm(),
                                             'join_form': OpenSpaceForm(auto_id='join_%s')})


@never_cache
def create_space(request):
    form = CreateSpaceForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST':
        if limited(request, 'create', 10):
            return HttpResponse('Too many rooms created. Try again in 10 minutes.', status=429)
        if form.is_valid():
            password = form.cleaned_data['password']
            for _ in range(5):
                try:
                    with transaction.atomic():
                        space = Space.objects.create(space_id=secrets.token_hex(6),
                            name=form.cleaned_data['name'],
                            password=make_password(password) if password else '')
                    break
                except IntegrityError:
                    continue
            else:
                return HttpResponse('Could not generate a room code. Please try again.', status=503)
            unlock(request, space)
            messages.success(request, 'Room created. Save your room code before leaving this computer.')
            return redirect('dashboard', space_id=space.space_id)
    return render(request, 'core/create_space.html', {'form': form})


@never_cache
def open_space(request):
    form = OpenSpaceForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST':
        if limited(request, 'join', 30):
            return HttpResponse('Too many attempts. Try again in 10 minutes.', status=429)
        if form.is_valid():
            space = Space.objects.filter(space_id=form.cleaned_data['space_id']).first()
            if space and not space.is_expired and (not space.password or check_password(form.cleaned_data['password'], space.password)):
                unlock(request, space)
                return redirect('dashboard', space_id=space.space_id)
            form.add_error(None, 'Room unavailable or password incorrect. Check the code, password, and expiry date.')
    return render(request, 'core/open_space.html', {'form': form})


@require_POST
def exit_space(request):
    request.session.flush()
    messages.info(request, 'Room locked on this device.')
    return redirect('home')


def room_usage(space):
    files = space.files.aggregate(size=Sum('file_size'))['size'] or 0
    notes = sum(len(note.content.encode('utf-8')) for note in space.notes.all())
    return files + notes


@room_required
def dashboard(request, space_id):
    space = request.room
    usage = room_usage(space)
    return render(request, 'core/dashboard.html', {'space': space, 'notes': space.notes.all(),
        'files': space.files.all(), 'note_form': NoteForm(), 'file_form': SpaceFileForm(),
        'usage_mb': round(usage / 1024 / 1024, 1),
        'usage_percent': min(100, round(usage / settings.MAX_ROOM_BYTES * 100))})


@require_POST
@room_required
def add_note(request, space_id):
    form = NoteForm(request.POST)
    if form.is_valid():
        with transaction.atomic():
            space = Space.objects.select_for_update().get(pk=request.room.pk)
            if space.notes.count() >= 100 or room_usage(space) + len(form.cleaned_data['content'].encode('utf-8')) > settings.MAX_ROOM_BYTES:
                messages.error(request, 'Room limit reached (100 notes / 100 MB). Delete something first.')
            else:
                Note.objects.create(space=space, title=form.cleaned_data['title'] or 'Untitled note', content=form.cleaned_data['content'])
                messages.success(request, 'Text saved. You can download it as a TXT file.')
    else:
        messages.error(request, 'Enter text up to 1 MB and a title up to 200 characters.')
    return redirect('dashboard', space_id=space_id)


@require_POST
@room_required
def delete_note(request, space_id, note_id):
    get_object_or_404(Note, id=note_id, space=request.room).delete()
    messages.success(request, 'Note deleted.')
    return redirect('dashboard', space_id=space_id)


@require_POST
@room_required
def upload_file(request, space_id):
    uploads = request.FILES.getlist('file')
    forms = [SpaceFileForm({}, {'file': upload}) for upload in uploads]
    valid = [form.is_valid() for form in forms]
    if not uploads:
        messages.error(request, 'Choose files to upload.')
    elif not all(valid):
        for form in forms:
            for error in form.errors.get('file', []):
                messages.error(request, error)
    else:
        with transaction.atomic():
            space = Space.objects.select_for_update().get(pk=request.room.pk)
            if space.files.count() + len(uploads) > 100 or room_usage(space) + sum(f.size for f in uploads) > settings.MAX_ROOM_BYTES:
                messages.error(request, 'Room limit reached (100 files / 100 MB). Delete something first.')
            else:
                saved = []
                try:
                    for upload in uploads:
                        ext = Path(upload.name).suffix.lower()
                        saved.append(SpaceFile.objects.create(space=space, file=upload, filename=upload.name,
                            file_size=upload.size, file_type='image' if ext in {'.jpg', '.jpeg', '.png'} else 'text' if ext == '.txt' else 'document'))
                except Exception:
                    for item in saved:
                        item.file.delete(save=False)
                    raise
                messages.success(request, f'{len(uploads)} file(s) uploaded.')
    return redirect('dashboard', space_id=space_id)


@require_POST
@room_required
def delete_file(request, space_id, file_id):
    item = get_object_or_404(SpaceFile, id=file_id, space=request.room)
    item.file.delete(save=False)
    item.delete()
    messages.success(request, 'File deleted.')
    return redirect('dashboard', space_id=space_id)


@room_required
def download_file(request, space_id, file_id):
    item = get_object_or_404(SpaceFile, id=file_id, space=request.room)
    try:
        stream = item.file.open('rb')
    except FileNotFoundError:
        raise Http404('File unavailable.')
    preview = request.GET.get('preview') == '1' and item.file_type == 'image'
    response = FileResponse(stream, as_attachment=not preview, filename=item.filename)
    if preview:
        response['Content-Type'] = 'image/png' if Path(item.filename).suffix.lower() == '.png' else 'image/jpeg'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@room_required
def download_note(request, space_id, note_id):
    note = get_object_or_404(Note, id=note_id, space=request.room)
    return FileResponse(io.BytesIO(note.content.encode('utf-8')), as_attachment=True,
                        filename=Path(note.title.replace('\\', '/')).name[:180] + '.txt', content_type='text/plain; charset=utf-8')


@room_required
def download_all(request, space_id):
    archive = tempfile.SpooledTemporaryFile(max_size=5 * 1024 * 1024)
    try:
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as bundle:
            for item in request.room.files.all():
                with item.file.open('rb') as source, bundle.open(f'files/{item.pk}-{Path(item.filename).name}', 'w') as target:
                    while chunk := source.read(64 * 1024):
                        target.write(chunk)
            for note in request.room.notes.all():
                title = Path(note.title.replace('\\', '/')).name[:180]
                bundle.writestr(f'notes/{note.pk}-{title}.txt', note.content)
    except Exception:
        archive.close()
        raise
    archive.seek(0)
    return FileResponse(archive, as_attachment=True, filename=f'labspace-{space_id}.zip')
