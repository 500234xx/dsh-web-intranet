import React from 'react';

if (React && typeof React === 'object' && !React.Component) {
  React.Component = class Component {
    constructor(props) {
      this.props = props;
    }
  };
}
if (React && typeof React === 'object' && !React.PureComponent) {
  React.PureComponent = React.Component;
}
