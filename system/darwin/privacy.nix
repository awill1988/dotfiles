{ ... }:
{
  # This changes new-document defaults; existing iCloud sync is user-managed.
  system.defaults.NSGlobalDomain.NSDocumentSaveNewDocumentsToCloud = false;

  # A name/password prompt avoids listing local accounts at the login window.
  system.defaults.loginwindow.SHOWFULLNAME = true;
}
