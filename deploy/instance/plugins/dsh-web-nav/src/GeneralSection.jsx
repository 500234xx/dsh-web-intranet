import React from 'react';

const ALLOWED_GENERAL_ITEMS = [
  'appearance',
  'font-size',
  'language',
  'transcript-view',
  'composer-enter',
  'shortcuts',
];

export function GeneralSection({ renderSlot }) {
  return (
    <div className="dsh-st-general" data-testid="dsh-general-settings">
      {ALLOWED_GENERAL_ITEMS.map((id) => (
        <div key={id} className="dsh-st-item-group" data-general-item={id}>
          {renderSlot('settings.general.item', {}, { only: id })}
        </div>
      ))}
    </div>
  );
}
