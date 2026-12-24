from django.contrib import admin

from .models import Entry, Friendship, Match, Player, Tournament

admin.site.register([Entry, Friendship, Match, Player, Tournament])
