from django.contrib import admin

from .models import EmailLog, Notification

admin.site.register([EmailLog, Notification])
