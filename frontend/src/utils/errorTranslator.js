import i18n from '../i18n';

const ERROR_STRING_MAPPINGS = {
  "Failed to access Google Drive. Your authorization token may have expired or been revoked. Please reconnect your account.":
    "errors.googleDriveTokenExpired",
  "Failed to refresh Google Drive token. Please try disconnecting and reconnecting your account.":
    "errors.googleDriveRefreshFailed",
  "This link requires an email address to view.":
    "errors.linkRequiresEmail",
  "This link is password-protected. Please enter the password to continue.":
    "errors.linkPasswordProtected",
  "NDA acceptance is required to view this content.":
    "errors.linkNdaRequired",
  "Verification token is valid. Please confirm access.":
    "errors.linkVerificationTokenValid",
  "This link has expired.":
    "errors.linkExpired",
  "Document is not yet ready for viewing.":
    "errors.documentNotReady",
  "This link is not password protected.":
    "errors.linkNotPasswordProtected",
  "Password verified successfully.":
    "errors.passwordVerified",
  "Invalid password.":
    "errors.invalidPassword",
  "This link does not require an NDA.":
    "errors.linkNoNdaRequired",
  "NDA accepted successfully.":
    "errors.ndaAccepted",
  "This link does not require an email address.":
    "errors.linkNoEmailRequired",
  "An unexpected error occurred: link target is missing.":
    "errors.linkTargetMissing",
  "Access granted.":
    "errors.accessGranted",
  "Could not send verification email. Please try again later.":
    "errors.verificationEmailFailed",
  "Verification link sent. Please check your email to continue.":
    "errors.verificationEmailSent",
  "Token is required.":
    "errors.tokenRequired",
  "Verification context mismatch. Please request a new verification link.":
    "errors.verificationContextMismatch",
  "The verification link has expired or is invalid.":
    "errors.verificationLinkExpired",
  "Access granted successfully.":
    "errors.accessGranted",
  "The verification link has already been used or is invalid.":
    "errors.verificationLinkUsed",
  "Authorization required to view this content.":
    "errors.authorizationRequired",
  "You do not have permission to view this document.":
    "errors.noPermissionToView",
  "Document has too many pages to generate a preview.":
    "errors.documentTooManyPages",
  "Password-protected PDFs cannot be previewed.":
    "errors.pdfPasswordProtected",
  "Password-protected Office documents cannot be previewed.":
    "errors.officePasswordProtected",
  "An error occurred during preview generation.":
    "errors.previewGenerationFailed",
  "The preview could not be generated.":
    "errors.previewCouldNotBeGenerated",
  "A document with this name already exists in this location.":
    "errors.documentNameExists",
  "A folder with this name already exists in this location.":
    "errors.folderNameExists",
  "PKCE with code_challenge_method=S256 is required.":
    "errors.oauthPkceRequired",
  "At least one requested permission scope must be granted.":
    "errors.oauthScopeRequired",
  "Disallowed redirect URI scheme.":
    "errors.oauthInvalidRedirectUri",
  "This email address is not authorized to access this link.":
    "errors.emailNotAuthorized",
  "Only top-level synced folders can be unlinked. Unlink the parent synced folder instead.":
    "errors.unlinkTopLevelOnly",
  "This folder is not synced with Documents.":
    "errors.folderNotSynced",
  "Only personal folders can be synced to datarooms.":
    "errors.onlyPersonalFoldersSync",
  "Cannot add a synced folder inside an already synced folder.":
    "errors.cannotAddSyncedInsideSynced",
  "Cannot move a subfolder out of a synced folder tree.":
    "errors.cannotMoveSubfolderOutOfSynced",
  "Cannot move a synced folder inside another synced folder.":
    "errors.cannotMoveSyncedIntoSynced",
  "External signing is only supported for single-document share links.":
    "errors.externalSigningSingleDocOnly",
  "External signing is only supported for PDF documents.":
    "errors.externalSigningPdfOnly",
  "External signing is not enabled for this link.":
    "errors.externalSigningDisabled",
  "A verified email address is required for external signing.":
    "errors.externalSigningVerifiedEmailRequired",
  "Your signed copy has already been accepted and locked.":
    "errors.externalSigningAlreadyAccepted",
  "Uploaded file is not a valid PDF document.":
    "errors.externalSigningInvalidPdf",
  "Only PDF files (.pdf) are accepted for external signing.":
    "errors.externalSigningPdfExtensionOnly",
  "Only submitted signatures can be accepted.":
    "errors.externalSigningCannotAccept",
  "Correction can only be requested for submitted signatures.":
    "errors.externalSigningCannotRequestCorrection",
  "Correction cannot be requested because the original share link is no longer active for external signing.":
    "errors.externalSigningCorrectionLinkInactive",
  "This upload session has already been consumed or superseded. Please upload the signed PDF again.":
    "errors.externalSigningUploadSuperseded",
  "Accepted signatures cannot be deleted.":
    "errors.externalSigningCannotDeleteAccepted",
  "This signed PDF was replaced while you were reviewing it. Refresh and review the latest copy before continuing.":
    "errors.externalSigningRevisionConflict",
  "Upload session has expired. Please upload the signed PDF again.":
    "errors.externalSigningSessionExpired",
  "No pending external signature upload found for this session.":
    "errors.externalSigningNoPendingUpload",
  "Upload storage key does not match the authorized signing session.":
    "errors.externalSigningSessionMismatch",
  "Invalid source_version_id for this document.":
    "errors.externalSigningInvalidVersion",
  "Document version not found.":
    "errors.documentVersionNotFound",
  "Uploaded file could not be verified on storage.":
    "errors.externalSigningStorageVerifyFailed",
  "Upload blocked: security scan detected a potentially malicious file.":
    "errors.malwareDetected",
  "Upload could not be verified by security scanner. Please try again later.":
    "errors.malwareScannerUnavailable",
  "This link is no longer active.":
    "errors.linkNoLongerActive",
  "File size exceeds the maximum allowed limit.":
    "errors.fileSizeExceedsLimit",
  "You do not have permission to review this signed copy.":
    "errors.externalSigningNoReviewPermission",
  "You do not have permission to download this signed copy.":
    "errors.externalSigningNoDownloadPermission",
  "Direct email sharing has been disabled by an administrator.":
    "errors.directEmailSharingDisabled",
  "Email delivery is not configured on this server.":
    "errors.emailNotConfigured",
  "You do not have permission to send invitations for this share link.":
    "errors.noPermissionToSendInvitation",
  "Inactive share links cannot be sent via email.":
    "errors.inactiveLinkCannotSendEmail",
  "Expired share links cannot be sent via email.":
    "errors.expiredLinkCannotSendEmail",
  "Cannot send an invitation for a deleted document.":
    "errors.deletedDocumentCannotSendEmail",
  "External signing requires a valid PDF document.":
    "errors.externalSigningPdfOnly",
  "Some recipients are not in this link's allowlist. Update the link allowlist first.":
    "errors.recipientsNotInAllowlist",
  "Inactive file requests cannot be sent via email.":
    "errors.inactiveFileRequestCannotSendEmail",
  "Expired file requests cannot be sent via email.":
    "errors.expiredFileRequestCannotSendEmail",
  "Cannot send an invitation for a file request whose folder was deleted.":
    "errors.deletedFolderCannotSendEmail",
  "Email queue is temporarily unavailable. Please try again later.":
    "errors.emailQueueUnavailable",
  "Paperless-ngx integration is not configured for this organization.":
    "errors.paperlessNotConfigured",
  "Only accepted external signature submissions can be archived to Paperless-ngx.":
    "errors.paperlessSubmissionNotAccepted",
  "This submission is already archived or currently being archived to Paperless-ngx.":
    "errors.paperlessAlreadyArchived",
  "Archive queue is temporarily unavailable. Please try again later.":
    "errors.paperlessQueueUnavailable",
  "Provide an API token explicitly when testing a different Base URL.":
    "errors.paperlessTokenRequiredForNewUrl",
  "Document is not ready for archiving yet.":
    "errors.paperlessDocumentNotReady",
  "Original file is not available for this document version.":
    "errors.paperlessDocumentFileUnavailable",
  "Archiving is blocked due to an unresolved security threat on this document.":
    "errors.paperlessDocumentBlockedSecurity",
  "This document version is already archived or currently being archived to Paperless-ngx.":
    "errors.paperlessVersionAlreadyArchived",
  "This file type is not supported for Paperless-ngx archiving.":
    "errors.paperlessUnsupportedFileType",
};

const DYNAMIC_ERROR_PATTERNS = [
  {
    pattern: /^Uploading this file would exceed your storage quota of (\d+(?:\.\d+)?) MB\.$/,
    handler: (match) => i18n.t('errors.storageQuotaExceeded', { quota: match[1] }),
  },
  {
    pattern: /^(Uploading this file|Syncing this folder|Adding these items) would exceed the Dataroom storage limit of (\d+(?:\.\d+)?) MB\.$/,
    handler: (match) => {
      const keyMap = {
        'Uploading this file': 'errors.dataroomStorageLimitExceeded',
        'Syncing this folder': 'errors.dataroomSyncStorageLimitExceeded',
        'Adding these items': 'errors.dataroomAddStorageLimitExceeded',
      };
      return i18n.t(keyMap[match[1]], { limit: match[2] });
    },
  },
  {
    pattern: /^File size exceeds the maximum allowed limit of (\d+(?:\.\d+)?)MB\.$/,
    handler: (match) => i18n.t('errors.fileSizeExceedsLimitMb', { limit: match[1] }),
  },
];

/**
 * Translates backend error messages or objects to current i18n language string.
 * @param {Error|string|Array} errorOrDetail - Axios error object or raw message string.
 * @param {string} [fallbackKey] - Optional fallback key if message is unmapped.
 * @returns {string} Localized error message string.
 */
export function getLocalizedErrorMessage(errorOrDetail, fallbackKey) {
  let rawDetail = '';
  const resData = errorOrDetail?.response?.data;

  if (typeof errorOrDetail === 'string') {
    rawDetail = errorOrDetail;
  } else if (Array.isArray(errorOrDetail)) {
    rawDetail = errorOrDetail.flat().join(' ');
  } else if (typeof resData === 'string') {
    rawDetail = resData;
  } else if (Array.isArray(resData)) {
    rawDetail = resData.flat().join(' ');
  } else if (resData && typeof resData === 'object') {
    if (resData.detail && typeof resData.detail === 'string') {
      rawDetail = resData.detail;
    } else if (resData.error_description && typeof resData.error_description === 'string') {
      rawDetail = resData.error_description;
    } else if (resData.message && typeof resData.message === 'string') {
      rawDetail = resData.message;
    } else if (resData.name && Object.keys(resData).length === 1) {
      rawDetail = [resData.name].flat().join(' ');
    } else {
      const fieldErrors = [];
      for (const [key, val] of Object.entries(resData)) {
        const messages = Array.isArray(val) ? val.flat() : [val];
        const text = messages
          .map((m) => (typeof m === 'object' && m !== null ? JSON.stringify(m) : String(m)))
          .join(', ');
        if (key === 'non_field_errors' || key === 'error') {
          fieldErrors.push(text);
        } else {
          const formattedKey = key.replace(/_/g, ' ');
          fieldErrors.push(`${formattedKey}: ${text}`);
        }
      }
      if (fieldErrors.length > 0) {
        rawDetail = fieldErrors.join(' | ');
      }
    }
  } else if (errorOrDetail?.message) {
    rawDetail = errorOrDetail.message;
  }

  if (rawDetail) {
    if (ERROR_STRING_MAPPINGS[rawDetail]) {
      return i18n.t(ERROR_STRING_MAPPINGS[rawDetail]);
    }

    for (const { pattern, handler } of DYNAMIC_ERROR_PATTERNS) {
      const match = rawDetail.match(pattern);
      if (match) {
        return handler(match);
      }
    }

    return rawDetail;
  }

  if (fallbackKey) {
    return i18n.t(fallbackKey);
  }

  return i18n.t('common.errorOccurred', { defaultValue: 'An unexpected error occurred.' });
}
