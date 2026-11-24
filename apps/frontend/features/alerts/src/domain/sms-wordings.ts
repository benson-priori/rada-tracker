export type { WordingOut, WordingVersionOut } from "@rada/contracts";

/** Where the API names the rule a refused wording breaks. */
export const WORDING_TEXT_FIELD = "body.text";

const RULES: Readonly<Record<string, string>> = {
  empty: "Write the wording; it can't be empty.",
  too_long: "The wording is too long. Keep it to 1,000 characters at most.",
  placeholder_not_bare:
    "Write each placeholder exactly as shown, like {name}, and don't leave a brace on its own.",
  placeholders_changed:
    "Use each of this wording's placeholders exactly once, and no others. They are listed above the box.",
  not_gsm7:
    "Use plain SMS characters only. An emoji, a symbol or a letter outside the SMS alphabet can't be sent.",
  control_characters: "Keep the wording on one line, with no line breaks or hidden characters.",
  opening_not_rada: "Start the wording with the word Rada, so people know who sent it.",
  fixed_clause_missing:
    "This wording has lost a sentence it must keep to protect people from fraud. Compare it with the approved seed.",
  phone_shaped: "Remove the phone number. A number to call or pay is never written into a wording.",
  link: "Remove the link. A link can only come from its placeholder, with a space before it and a space, punctuation or the end of the text after it.",
  number: "Remove the number. The numbers in a text come only from its placeholders.",
  too_many_segments:
    "With the longest values filled in, this wording needs more than two SMS. Make it shorter.",
  placeholder_glued: "Put a space or punctuation between each placeholder and the words around it.",
};

/** The plain-words reason for a refused wording, from the rule the API named. */
export function wordingRefusal(rule: string): string {
  return (
    RULES[rule] ?? "Rada refused this wording. Compare it with the approved seed and try again."
  );
}
