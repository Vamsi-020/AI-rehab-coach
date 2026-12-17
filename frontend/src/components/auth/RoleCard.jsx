import React from 'react';
import { ArrowRightIcon } from '../common/Icons';

const RoleCard = ({ card, onSelect }) => {
  const Icon = card.icon;

  return (
    <button
      type="button"
      className="role-select-card"
      data-role={card.id}
      onClick={onSelect}
    >
      <div className="role-select-card-header">
        <div
          className="role-select-card-icon"
          style={{ background: card.iconBg, color: card.iconColor }}
        >
          <Icon size={18} />
        </div>
        <div className="role-select-card-titles">
          <div className="role-select-card-title">{card.title}</div>
          <div className="role-select-card-subtitle" style={{ color: card.iconColor }}>
            {card.subtitle}
          </div>
        </div>
      </div>
      <p className="role-select-card-desc">{card.description}</p>
      <div className="role-select-card-cta">
        <span>{card.cta}</span>
        <ArrowRightIcon size={14} />
      </div>
    </button>
  );
};

export default RoleCard;
