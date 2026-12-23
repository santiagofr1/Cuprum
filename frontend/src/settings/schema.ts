import data from "./schema.json";

export interface Spec {
  type?: string;
  description?: string;
  minimum?: number;
  maximum?: number;
  exclusiveMinimum?: number;
  enum?: string[];
  values?: Spec;
}

export type TableName = keyof typeof data;

export function spec(table: TableName, key: string): Spec {
  return (data as unknown as Record<string, Record<string, Spec>>)[table][key];
}
