from .. import cloudcopy
from .dropbox import Dropbox
from .gdrive import GoogleDrive
from .s3 import S3
from .sftp import Sftp
from .webdav import WebDAV
from .onedrive import OneDrive

cloudcopy.PROVIDERS.setdefault("google_drive", lambda token: GoogleDrive(token))
cloudcopy.PROVIDERS.setdefault("onedrive", lambda token: OneDrive(token))
cloudcopy.PROVIDERS.setdefault("dropbox", lambda token: Dropbox(token))
cloudcopy.PROVIDERS.setdefault("s3", lambda token: S3(token))
cloudcopy.PROVIDERS.setdefault("sftp", lambda token: Sftp(token))
cloudcopy.PROVIDERS.setdefault("webdav", lambda token: WebDAV(token))
