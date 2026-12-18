from .. import cloudcopy
from .gdrive import GoogleDrive
from .onedrive import OneDrive

cloudcopy.PROVIDERS.setdefault("google_drive", lambda token: GoogleDrive(token))
cloudcopy.PROVIDERS.setdefault("onedrive", lambda token: OneDrive(token))
