"""How gunicorn serves the backend on the college's server (ops/backend.Dockerfile).

gunicorn reads this file from the folder it starts in. A worker that answers no
request for `timeout` seconds is killed and its request lost. The semester's
permit batch runs inside its request, and at the college's size it took 36 s
on a developer's machine (`make measure`, phase 8): the default of 30 s would
cut it off. The batch resumes where it stopped, but the office would see an
error first.
"""

bind = "0.0.0.0:8000"
workers = 3
timeout = 120
graceful_timeout = 30
accesslog = "-"
# The path without its query, and no referring page: a search's text is a student's name or
# number, and it would stay in the server's log for as long as the log is kept (F-042).
access_log_format = '%(h)s %(t)s "%(m)s %(U)s %(H)s" %(s)s %(b)s %(L)s'
