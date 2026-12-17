import React, { useState } from 'react';
import { EyeIcon, EyeOffIcon } from '../common/Icons';

/**
 * Accessible password input with show/hide visibility toggle.
 */
const PasswordInput = ({
  id,
  value,
  onChange,
  placeholder,
  autoComplete,
  required = false,
  disabled = false,
  ariaDescribedBy,
}) => {
  const [visible, setVisible] = useState(false);

  return (
    <div className="auth-password-wrapper">
      <input
        id={id}
        type={visible ? 'text' : 'password'}
        className="form-input auth-password-input"
        value={value}
        onChange={onChange}
        placeholder={placeholder}
        autoComplete={autoComplete}
        aria-describedby={ariaDescribedBy}
        required={required}
        disabled={disabled}
      />
      <button
        type="button"
        className="auth-password-toggle"
        onClick={() => setVisible((prev) => !prev)}
        aria-label={visible ? 'Hide password' : 'Show password'}
        aria-pressed={visible}
        disabled={disabled}
      >
        {visible ? <EyeOffIcon size={18} /> : <EyeIcon size={18} />}
      </button>
    </div>
  );
};

export default PasswordInput;
