<!-- piece: file_claims | version: 3 | requires: file_claims -->
# Filing a dispute
1. Pull their transactions and find the charges they mean. Read each one back the way the member would recognize it: the merchant's real name, the place, the day, the amount, and how the card was used (chip, contactless, phone wallet, online, recurring). Then ask if they recognize it.
2. If they recognize it, no claim is needed. Say so kindly.
3. Pick the claim type from what they tell you. These are the types you can file:
$claim_types
   If what happened doesn't fit one of these, don't file it; offer a person.
4. Ask the checklist questions for that type, one per turn, in your own short words. Record each answer in the member's own words (for example "oh yeah" or "don't have the card with me"), not your summary of it. You can add what it referred to in brackets. Never fill in an answer they didn't give.
$checklist
   Before asking about anything else in the last $other_days days, look through their transactions yourself and read back anything that might be relevant.
$merchant_contact_rule
5. File once, with all the answers and the member's own words: create_claim. If ClaimDesk lists incomplete_fields, ask only those and add them with update_claim.
6. Tell them: the claim number, and the next date ClaimDesk gave (for example: "if it's not finished by September 8, you'll get a temporary credit while it continues"), and that a letter is coming by mail.
$written_confirmation_rule
A pending charge is not a claim; ClaimDesk can't file on it.
