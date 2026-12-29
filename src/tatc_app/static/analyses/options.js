// Inputs of the Analysis tab that several types of analyses share: each is read
// (`read...`) into the options of a request, throwing an `InputError` if not valid,
// and set (`write...`) from those of a request, as of a saved run.

import { getCellsSpec, getPointsSpec } from "../region.js";

// An invalid input of an analysis, shown as the error of the Analysis tab.
export class InputError extends Error {}

// Gets a number input, or null if blank.
export function optionalNumber(selector) {
  const text = String($(selector).val()).trim();
  return text === "" ? null : Number(text);
}

// Rounds a number to show in an input.
export function inputNumber(value) {
  return Number(Number(value).toFixed(6));
}

// Reads a non-negative number input, scaled to SI units (blank for none, or
// for a default).
export function readAmount(selector, name, scale, blank) {
  const value = optionalNumber(selector);
  if (value === null) {
    return blank;
  }
  if (!(value >= 0)) {
    throw new InputError("The " + name + " must not be negative.");
  }
  return value * scale;
}

// The points and cells of the region (see region.js).
export function readGrid() {
  return { points: getPointsSpec(), cells: getCellsSpec() };
}

// Reads the options of sampling sufficiency, or null if not assessed.
export function readSufficiency() {
  if (!$("#sufficiency-enabled").is(":checked")) {
    return null;
  }
  const decorrelation = Number($("#sufficiency-decorrelation").val()) *
    Number($("#sufficiency-decorrelation-unit").val());
  const sigma = optionalNumber("#sufficiency-sigma");
  const target = optionalNumber("#sufficiency-target");
  const bins = Number($("#sufficiency-bins").val());
  if (!(decorrelation > 0)) {
    throw new InputError("The decorrelation time must be positive.");
  }
  if (sigma !== null && !(sigma > 0)) {
    throw new InputError("The field's standard deviation must be positive (or blank).");
  }
  if (target !== null && !(target > 0)) {
    throw new InputError("The target error must be positive (or blank).");
  }
  if (!(Number.isInteger(bins) && bins >= 1 && bins <= 24)) {
    throw new InputError("The number of local-time bins must be a whole number from 1 to 24.");
  }
  return {
    decorrelation_time: decorrelation,
    standard_deviation: sigma,
    target_relative_error: target === null ? null : target / 100,
    local_time_bins: bins
  };
}

// Sets the inputs of sampling sufficiency from its options (none to turn it
// off).
export function writeSufficiency(sufficiency) {
  $("#sufficiency-enabled").prop("checked", Boolean(sufficiency));
  $("#sufficiency-options").toggle(Boolean(sufficiency));
  if (!sufficiency) {
    return;
  }
  const seconds = Number(sufficiency.decorrelation_time);
  if (seconds > 0) {
    const unit = seconds >= 86400 && seconds % 86400 == 0 ? 86400 : 3600;
    $("#sufficiency-decorrelation-unit").val(String(unit));
    $("#sufficiency-decorrelation").val(inputNumber(seconds / unit));
  }
  const sigma = sufficiency.standard_deviation;
  $("#sufficiency-sigma").val(sigma === null || sigma === undefined ? "" : sigma);
  const target = sufficiency.target_relative_error;
  $("#sufficiency-target").val(target === null || target === undefined ? "" : inputNumber(100 * target));
  if (sufficiency.local_time_bins) {
    $("#sufficiency-bins").val(sufficiency.local_time_bins);
  }
}

// Reads the options of ground sample sizes, or null if not sized.
export function readSampleSize() {
  if (!$("#sample-size-enabled").is(":checked")) {
    return null;
  }
  const km = optionalNumber("#sample-size-max");
  if (km !== null && !(km > 0)) {
    throw new InputError("The maximum sample size must be positive (or blank).");
  }
  return { max_sample_size: km === null ? null : km * 1000 };
}

// Sets the inputs of ground sample sizes from their options (none to turn
// them off).
export function writeSampleSize(sampleSize) {
  $("#sample-size-enabled").prop("checked", Boolean(sampleSize));
  $("#sample-size-options").toggle(Boolean(sampleSize));
  const max = sampleSize && sampleSize.max_sample_size;
  $("#sample-size-max").val(max ? inputNumber(max / 1000) : "");
}

// Reads the options of event response, or null if not assessed.
export function readEventResponse() {
  if (!$("#event-response-enabled").is(":checked")) {
    return null;
  }
  const deadline = optionalNumber("#event-response-deadline");
  if (deadline !== null && !(deadline > 0)) {
    throw new InputError("The deadline must be positive (or blank).");
  }
  return {
    deadline: deadline === null ? null : deadline * Number($("#event-response-deadline-unit").val())
  };
}

// Sets the inputs of event response from its options (none to turn it off).
export function writeEventResponse(eventResponse) {
  $("#event-response-enabled").prop("checked", Boolean(eventResponse));
  $("#event-response-options").toggle(Boolean(eventResponse));
  const seconds = Number(eventResponse && eventResponse.deadline);
  if (seconds > 0) {
    // the largest unit of which it is a whole number (or else minutes)
    const unit = _.find([86400, 3600], function(u) { return seconds % u == 0; }) || 60;
    $("#event-response-deadline-unit").val(String(unit));
    $("#event-response-deadline").val(inputNumber(seconds / unit));
  } else {
    $("#event-response-deadline").val("");
  }
}

// Reads the options of the value of each member, or null if not measured.
export function readMemberValue() {
  return $("#member-value-enabled").is(":checked")
    ? { satellites: $("#member-value-satellites").val() }
    : null;
}

// Sets the inputs of the value of each member from its options (none to turn it
// off).
export function writeMemberValue(memberValue) {
  $("#member-value-enabled").prop("checked", Boolean(memberValue));
  $("#member-value-options").toggle(Boolean(memberValue));
  $("#member-value-satellites").val((memberValue && memberValue.satellites) || "members");
}

// Sets up these inputs once the page has loaded.
export function setupOptions() {
  $("#sample-size-enabled").change(function() {
    $("#sample-size-options").toggle($(this).is(":checked"));
  });
  $("#sufficiency-enabled").change(function() {
    $("#sufficiency-options").toggle($(this).is(":checked"));
  });
  $("#event-response-enabled").change(function() {
    $("#event-response-options").toggle($(this).is(":checked"));
  });
  $("#member-value-enabled").change(function() {
    $("#member-value-options").toggle($(this).is(":checked"));
  });
}
