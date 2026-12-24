from django import forms
from django.contrib.auth.forms import UserCreationForm

from .models import Player, Status, Tournament
from .pictures import PictureError, make_avatar


class TournamentForm(forms.ModelForm):
    class Meta:
        model = Tournament
        fields = ["name", "type", "max_players", "best_of", "starts_at", "location", "description", "show_code"]
        widgets = {
            "starts_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "description": forms.Textarea(attrs={"rows": 4}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["max_players"].widget.attrs["min"] = 2
        if self.instance.pk and self.instance.status != Status.NOT_STARTED:
            for name in ("type", "max_players", "best_of"):
                self.fields[name].disabled = True
                self.fields[name].help_text = "Fixed once the tournament starts."


class SignUpForm(UserCreationForm):
    """Makes the account and its player together."""

    class Meta(UserCreationForm.Meta):
        fields = ["username"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].max_length = 40
        self.fields["username"].widget.attrs["maxlength"] = 40
        self.fields["username"].help_text = "This is also your player name. Up to 40 characters."

    def clean_username(self):
        username = super().clean_username()
        if len(username) > 40:
            raise forms.ValidationError("Use 40 characters or fewer.")
        if Player.objects.filter(displayname__iexact=username).exists():
            raise forms.ValidationError("A player already has that name.")
        return username

    def save(self, commit=True):
        user = super().save(commit)
        Player.objects.create(user=user, displayname=user.username)
        return user


class PlayerForm(forms.ModelForm):
    picture = forms.FileField(
        required=False, help_text="JPEG, PNG or WebP, up to 5 MB.",
        widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
    )
    remove_picture = forms.BooleanField(required=False)

    class Meta:
        model = Player
        fields = ["displayname", "about_me"]
        widgets = {"about_me": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["displayname"].label = "Player name"
        if not self.instance.avatar_version:
            del self.fields["remove_picture"]

    def clean_picture(self):
        upload = self.cleaned_data["picture"]
        if not upload:
            return None
        try:
            return make_avatar(upload)
        except PictureError as e:
            raise forms.ValidationError(str(e))

    def save(self, commit=True):
        player = super().save(commit)
        if self.cleaned_data["picture"]:
            player.set_avatar(self.cleaned_data["picture"])
        elif self.cleaned_data.get("remove_picture"):
            player.set_avatar(None)
        return player
