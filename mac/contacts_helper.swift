// MessageMind local macOS Contacts reader. Requires user's explicit Contacts permission.
// stdout is contact JSON ONLY with --json; normal --check/--authorize never print PII.
// Never writes Contacts or sends data over the network.
import Foundation
import Contacts
import Darwin

func fail(_ reason: String, _ status: Int32 = 2) -> Never {
    fputs("MessageMind Contacts: \(reason)\n", stderr)
    exit(status)
}

final class PermissionResult: @unchecked Sendable {
    var approved = false
}

let args = CommandLine.arguments
// A bundled app launched without arguments is its one-time authorization UI.
let mode = args.count == 1 && Bundle.main.bundleIdentifier == "com.messagemind.contacts"
    ? "--authorize" : (args.count > 1 ? args[1] : "")
let snapshotPath = mode == "--snapshot" && args.count == 3 ? args[2] : nil
guard ["--check", "--authorize", "--json", "--snapshot"].contains(mode),
      (mode != "--snapshot" || snapshotPath != nil) else {
    fail("Usage: contacts_helper --authorize | --check | --json | --snapshot PATH")
}
umask(0o077)
let store = CNContactStore()
var status = CNContactStore.authorizationStatus(for: .contacts)

if mode == "--authorize" && status == .notDetermined {
    let done = DispatchSemaphore(value: 0)
    let permission = PermissionResult()
    store.requestAccess(for: .contacts) { granted, error in
        permission.approved = granted && error == nil
        done.signal()
    }
    if done.wait(timeout: .now() + .seconds(120)) == .timedOut {
        fail("Permission prompt timed out; open System Settings > Privacy & Security > Contacts")
    }
    if !permission.approved { fail("Access not granted; enable Contacts access in System Settings") }
    status = CNContactStore.authorizationStatus(for: .contacts)
}

guard status == .authorized else {
    fail("Contacts access is not fully authorized; open System Settings > Privacy & Security > Contacts")
}
if mode == "--check" || mode == "--authorize" {
    print("Contacts access authorized. MessageMind can read contacts on this Mac.")
    exit(0)
}

// Include only fields needed for display-name matching; no images, notes, addresses.
let keys: [CNKeyDescriptor] = [
    CNContactGivenNameKey as CNKeyDescriptor,
    CNContactMiddleNameKey as CNKeyDescriptor,
    CNContactFamilyNameKey as CNKeyDescriptor,
    CNContactNicknameKey as CNKeyDescriptor,
    CNContactOrganizationNameKey as CNKeyDescriptor,
    CNContactPhoneNumbersKey as CNKeyDescriptor,
    CNContactEmailAddressesKey as CNKeyDescriptor
]
let request = CNContactFetchRequest(keysToFetch: keys)
request.unifyResults = true

var records: [[String: Any]] = []
do {
    try store.enumerateContacts(with: request) { contact, stop in
        let fullName = [contact.givenName, contact.middleName, contact.familyName]
            .filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
            .joined(separator: " ").trimmingCharacters(in: .whitespacesAndNewlines)
        let name = !fullName.isEmpty ? fullName :
            (!contact.nickname.isEmpty ? contact.nickname : contact.organizationName)
        guard !name.isEmpty && name.count <= 160 else { return }
        let phones = contact.phoneNumbers.map { $0.value.stringValue }
        let emails = contact.emailAddresses.map { $0.value as String }
        let addresses = phones + emails
        if !addresses.isEmpty {
            records.append(["name": name, "addresses": addresses])
        }
    }
} catch {
    fail("Failed to read authorized contacts (check macOS privacy permissions)")
}
do {
    let data = try JSONSerialization.data(withJSONObject: records)
    if let output = snapshotPath {
        try data.write(to: URL(fileURLWithPath: output), options: .atomic)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: output)
    } else {
        FileHandle.standardOutput.write(data)
    }
} catch {
    fail("Unable to encode contact data")
}
