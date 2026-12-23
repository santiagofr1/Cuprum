// Writes the value of a control only while the person is not in it: what is half typed ("1.", "-") is not overwritten.
export const keepValue = (value: string) => (node: HTMLInputElement) => {
  if (document.activeElement !== node && node.value !== value) node.value = value;
};
