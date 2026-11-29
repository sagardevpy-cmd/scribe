import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useNavigate } from "react-router";
import { isFieldError } from "../../api/client";
import { queryKeys } from "../../api/endpoints";
import type { Draft } from "../../api/types";
import { useWorkspace } from "../../state/workspace";

export type FieldErrors = Record<string, string>;

export function useDraftForm<T>(create: (workspaceId: string, body: T) => Promise<Draft>, fieldMap: Record<string, string> = {}) {
  const ws = useWorkspace();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [lastError, setLastError] = useState<unknown>(null);
  const summaryRef = useRef<HTMLDivElement>(null);

  const mutation = useMutation({
    mutationFn: (body: T) => create(ws.workspaceId, body),
    onSuccess: async (draft) => {
      queryClient.setQueryData(queryKeys.draft(draft.id), draft);
      await navigate(ws.path(`drafts/${draft.id}`));
    },
    onError: (error) => {
      setLastError(error);
      if (isFieldError(error) && Object.keys(error.fields).length) {
        const mapped: FieldErrors = {};
        for (const [k, v] of Object.entries(error.fields)) mapped[fieldMap[k] ?? k] = v;
        setErrors(mapped);
        setFormError(null);
      } else {
        setFormError(error.message);
      }
      window.setTimeout(() => summaryRef.current?.focus(), 0);
    },
  });

  const submit = (errs: FieldErrors, body: T | null) => {
    setErrors(errs);
    setFormError(null);
    setLastError(null);
    if (Object.keys(errs).length || !body) {
      window.setTimeout(() => summaryRef.current?.focus(), 0);
      return;
    }
    mutation.mutate(body);
  };

  return { errors, setErrors, formError, lastError, summaryRef, submit, pending: mutation.isPending };
}

export function errorList(errors: FieldErrors, ids: Record<string, string>): { id: string; message: string }[] {
  return Object.entries(errors).map(([k, message]) => ({ id: ids[k] ?? k, message }));
}
