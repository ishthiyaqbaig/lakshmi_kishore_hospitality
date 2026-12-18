# Intern 4 / Administration owner issue: doctor department assignment

**Status:** Handoff only. No IAM/Admin source, shared account, permission, or Neon record was changed.

## Observed configuration and failure

The authorized `doctor.ish` account was previously inspected read-only and found to have an active account, an active R-03 Doctor role assignment with a NULL department, an active Doctor workspace grant, and a DoctorProfile associated with `OPD-GEN` / `LKSH`. The R-03 assignment therefore does not match the DoctorProfile scope. Under the corrected FR-APT doctor-specific read contract, this mismatch is denied and audited; it does not yield a department-wide fallback.

The Administration account workflow can create a doctor role assignment without a department, and DoctorProfile creation permits a profile whose department does not match that role assignment. The current Administration UI shows existing role assignments but cannot edit an assignment's department. This allows future misprovisioning and leaves the existing account unable to resolve its department-scoped doctor access.

## Required administrator correction

Using the approved IAM/Admin workflow and authoritative hospital department catalog:

1. Confirm the account, active DoctorProfile, hospital and intended clinical department with the account owner. The department must be the profile's approved department (`OPD-GEN` / `LKSH` if it remains correct).
2. Create a new active R-03 assignment scoped to that exact department and ensure its Doctor workspace grant is active and effective.
3. Before retiring the old assignment, verify the new assignment's user, role, department, hospital scope, workspace grant and effective appointment/OPD read permissions. Confirm it resolves to the existing DoctorProfile; do not create a duplicate profile or grant broader department/hospital access.
4. Safely revoke/retire the incorrect NULL-department R-03 assignment and its obsolete grant according to IAM lifecycle/audit rules. Preserve historical audit records.
5. Have the doctor sign in again or refresh the active grant context, then verify own upcoming appointment visibility and assigned encounter access. Confirm another doctor cannot read the appointment and that Reception's authorized hospital-scoped access still works.

## Validation, audit and rollback requirements

- Validate before activation that the user is active, has one intended active DoctorProfile, the role is R-03, the department is active and clinical, its hospital matches the profile, and the Doctor workspace grant is active.
- Audit the assignment creation, workspace grant, verification and retirement with actor, timestamps and affected assignment identifiers in the approved IAM audit trail.
- Use an atomic/compensating workflow. If the new assignment or grant fails validation, leave the current assignment unchanged. Do not retire the old assignment until the replacement has passed verification. If retirement fails, retain the verified new assignment, surface the duplicate-active-assignment state to the IAM owner, and complete controlled cleanup without broadening access.
- Rollback, if required, must use the IAM owner-approved audited reactivation path and must not leave two active role assignments with divergent departments.

## Future provisioning correction

Intern 4 / Administration should make department required for R-03 doctor provisioning, reject a NULL/inactive/non-clinical department, and validate equality between the role assignment's hospital/department and the DoctorProfile's hospital/department before activating the account or workspace grant. Add provisioning regression cases for NULL, mismatch, inactive department and valid matching department. This change is outside Intern 5 scope and is not implemented in this branch.
