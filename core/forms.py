from pathlib import Path

from django import forms
from django.conf import settings
from PIL import Image, UnidentifiedImageError


def text_input(placeholder):
    return forms.TextInput(attrs={'class': 'form-control minimal-input', 'placeholder': placeholder})


class CreateSpaceForm(forms.Form):
    name = forms.CharField(required=False, max_length=80, label='Room name (optional)',
        widget=text_input('e.g. S3 Java Lab'))
    password = forms.CharField(required=False, max_length=128, strip=False, label='Password (optional)',
        widget=forms.PasswordInput(attrs={'class': 'form-control minimal-input', 'autocomplete': 'new-password'}))
    confirm_password = forms.CharField(required=False, max_length=128, strip=False, label='Confirm password',
        widget=forms.PasswordInput(attrs={'class': 'form-control minimal-input', 'autocomplete': 'new-password'}))

    def clean(self):
        data = super().clean()
        if data.get('password', '') != data.get('confirm_password', ''):
            raise forms.ValidationError('Passwords do not match.')
        return data


class OpenSpaceForm(forms.Form):
    space_id = forms.CharField(max_length=30, label='Room code', widget=text_input('Enter your room code'))
    password = forms.CharField(required=False, max_length=128, strip=False, label='Password (if set)',
        widget=forms.PasswordInput(attrs={'class': 'form-control minimal-input', 'autocomplete': 'current-password'}))

    def clean_space_id(self):
        return self.cleaned_data['space_id'].strip().lower()


class NoteForm(forms.Form):
    title = forms.CharField(max_length=200, required=False, widget=text_input('e.g. Experiment 01'))
    content = forms.CharField(strip=False, max_length=1024 * 1024,
        widget=forms.Textarea(attrs={'class': 'form-control minimal-input', 'rows': 5,
                                    'placeholder': 'Paste your code or lab notes here...'}))


class SpaceFileForm(forms.Form):
    file = forms.FileField()

    def clean_file(self):
        upload = self.cleaned_data['file']
        ext = Path(upload.name).suffix.lower()
        if ext not in {'.txt', '.jpg', '.jpeg', '.png', '.pdf'}:
            raise forms.ValidationError('Choose TXT, JPG, JPEG, PNG, or PDF files.')
        if upload.size > settings.MAX_FILE_BYTES:
            raise forms.ValidationError('Each file must be 20 MB or smaller.')
        try:
            if ext in {'.jpg', '.jpeg', '.png'}:
                with Image.open(upload) as image:
                    expected = 'PNG' if ext == '.png' else 'JPEG'
                    if image.format != expected:
                        raise forms.ValidationError('The image does not match its file extension.')
                    image.verify()
            elif ext == '.pdf' and upload.read(5) != b'%PDF-':
                raise forms.ValidationError('This file is not a valid PDF.')
            elif ext == '.txt':
                upload.read().decode('utf-8')
        except (UnidentifiedImageError, OSError, UnicodeDecodeError, Image.DecompressionBombError):
            raise forms.ValidationError('The file could not be read. Text files must use UTF-8.')
        finally:
            upload.seek(0)
        return upload
