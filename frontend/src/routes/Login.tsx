import { EmailAuth } from "../features/marketing/EmailAuth";

export function Login() {
  return <EmailAuth mode="login" />;
}

export function Signup() {
  return <EmailAuth mode="signup" />;
}
