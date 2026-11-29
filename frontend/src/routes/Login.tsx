import { PhoneAuth } from "../features/marketing/PhoneAuth";

export function Login() {
  return <PhoneAuth mode="login" />;
}

export function Signup() {
  return <PhoneAuth mode="signup" />;
}
