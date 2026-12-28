Feature: Share Link External Signing
  As a document owner and external signer
  I want to exchange externally signed PDF copies through a verified share link
  So that signed agreements can be reviewed, corrected, and locked with an audit trail

  Scenario: Verified signer submits a signed PDF and owner accepts it
    Given I am an authenticated user
    And I have a PDF document "MSA Contract.pdf"
    When I create an external signing share link for "MSA Contract.pdf"
    Then the share link should enforce verified email, downloads enabled, and watermark disabled
    When external signer "signer@example.com" completes email verification for the signing link
    And external signer "signer@example.com" uploads a signed PDF "MSA_signed.pdf"
    Then an external signature submission should exist for "signer@example.com" with status "submitted"
    And a "document_signature_submitted" automation event should be dispatched
    And the owner should be able to list and download the signed PDF from "signer@example.com"
    When the owner accepts the external signature submission from "signer@example.com"
    Then the external signature submission for "signer@example.com" should have status "accepted"
    And a "document_signature_accepted" automation event should be dispatched
    When external signer "signer@example.com" tries to request a new signed PDF upload
    Then the external signing request should fail with conflict

  Scenario: Owner requests correction and signer re-submits an updated signed PDF
    Given I am an authenticated user
    And I have a PDF document "Vendor Agreement.pdf" with an external signing share link
    And external signer "vendor@example.com" has submitted a signed PDF "vendor_v1.pdf"
    When the owner requests a correction for "vendor@example.com" with note "Please sign page 4 as well."
    Then the external signature submission for "vendor@example.com" should have status "correction_requested"
    And external signer "vendor@example.com" should see correction note "Please sign page 4 as well." on the share link
    When external signer "vendor@example.com" uploads a replacement signed PDF "vendor_v2.pdf"
    Then there should be 1 external signature submission for "vendor@example.com" with status "submitted" and cleared review note
    And the previous signed PDF file should be deleted from storage
    When the owner accepts the external signature submission from "vendor@example.com"
    Then the external signature submission for "vendor@example.com" should have status "accepted"

  Scenario: External signing enforces email verification, password, and NDA gates in order
    Given I am an authenticated user
    And I have a PDF document "NDA Contract.pdf" with a password and NDA protected external signing share link
    When external signer "gated@example.com" completes email verification for the signing link
    And external signer "gated@example.com" tries to request a new signed PDF upload
    Then the external signing request should require "password" authentication
    When external signer "gated@example.com" verifies the share link password "signpass"
    And external signer "gated@example.com" tries to request a new signed PDF upload
    Then the external signing request should require "nda" authentication
    When external signer "gated@example.com" accepts the share link NDA
    And external signer "gated@example.com" uploads a signed PDF "nda_signed.pdf"
    Then an external signature submission should exist for "gated@example.com" with status "submitted"

  Scenario: Multiple signers on the same external signing link remain isolated
    Given I am an authenticated user
    And I have a PDF document "Joint Consent.pdf" with an external signing share link
    And external signer "alice@example.com" completes email verification for the signing link
    And external signer "bob@example.com" completes email verification for the signing link
    When external signer "alice@example.com" starts a signed PDF upload "alice_signed.pdf"
    And external signer "bob@example.com" starts a signed PDF upload "bob_draft.pdf"
    And external signer "bob@example.com" tries to finalize using "alice@example.com"'s upload key
    Then the external signing request should be forbidden
    When external signer "alice@example.com" finalizes their signed PDF upload "alice_signed.pdf"
    And the owner accepts the external signature submission from "alice@example.com"
    Then external signer "bob@example.com" should see no submission on the share link
    When external signer "bob@example.com" uploads a signed PDF "bob_signed.pdf"
    Then an external signature submission should exist for "bob@example.com" with status "submitted"

  Scenario: Accepted signature remains auditable and flagged outdated after document update and link deletion
    Given I am an authenticated user
    And I have a PDF document "Board Resolution.pdf" with an external signing share link named "Exec Sign Link"
    And external signer "director@example.com" has submitted a signed PDF "resolution_signed.pdf"
    And the owner accepts the external signature submission from "director@example.com"
    When a newer version 2 is promoted for the document
    And the owner deletes the external signing share link
    Then the owner should still see the accepted submission for "director@example.com" labeled "Exec Sign Link" marked as outdated

  Scenario: Dataroom collaborator cannot access or manage external signatures while organization admin can
    Given I am an authenticated user
    And I have a PDF document "Confidential Deal.pdf" with an external signing share link
    And external signer "counterparty@example.com" has submitted a signed PDF "deal_signed.pdf"
    And the document is shared in a dataroom with collaborator "collab@example.com"
    When collaborator "collab@example.com" attempts to list, download, accept, or request correction on the submission
    Then all collaborator external signature requests should be denied
    When an organization admin "orgadmin@example.com" lists and downloads the submission
    Then the organization admin should see and download the submission from "counterparty@example.com"
